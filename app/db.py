"""Conexão com o Cassandra e os prepared statements da API.

Um ponto que vale o aluno reparar quando ler este arquivo: **existe uma consulta
preparada por padrão de acesso, e cada uma corresponde a uma tabela do
`init.cql`**. Não há consulta genérica, não há `ALLOW FILTERING`, não há
construção dinâmica de CQL. A API só sabe fazer o que o modelo de dados foi
desenhado para responder — e é exatamente isso que ela vai oferecer ao agente.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from cassandra import ConsistencyLevel
from cassandra.auth import PlainTextAuthProvider
from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile, Session
from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
from cassandra.query import dict_factory

from .config import cfg

log = logging.getLogger("bfapi.db")

# ---------------------------------------------------------------------------
# Uma consulta por padrão de acesso. A tabela de origem está no comentário.
# ---------------------------------------------------------------------------
CONSULTAS: dict[str, str] = {
    # pagamentos_por_nis — PRIMARY KEY ((nis), mes_referencia) DESC
    "pagamentos_por_nis": """
        SELECT nis, mes_referencia, mes_competencia, cpf, nome,
               uf, cd_municipio, nm_municipio, valor_parcela
          FROM bolsa_familia.pagamentos_por_nis
         WHERE nis = ?
    """,
    # pagamentos_por_municipio — PRIMARY KEY ((uf, cd_municipio), nis, mes_referencia)
    "pagamentos_por_municipio": """
        SELECT nis, mes_referencia, mes_competencia, cpf, nome,
               uf, cd_municipio, nm_municipio, valor_parcela
          FROM bolsa_familia.pagamentos_por_municipio
         WHERE uf = ? AND cd_municipio = ?
    """,
    # pagamentos_por_municipio_valor — clustering por valor_parcela DESC.
    # O "top N" sai de graça: a ordenação já está no layout físico da partição.
    "maiores_por_municipio": """
        SELECT nis, mes_referencia, mes_competencia, cpf, nome,
               uf, cd_municipio, nm_municipio, valor_parcela
          FROM bolsa_familia.pagamentos_por_municipio_valor
         WHERE uf = ? AND cd_municipio = ?
    """,
    # pagamentos_por_uf — o anti-pattern do laboratório: 27 partições,
    # as maiores com mais de 2 milhões de linhas.
    "pagamentos_por_uf": """
        SELECT nis, mes_referencia, mes_competencia, cpf, nome,
               uf, cd_municipio, nm_municipio, valor_parcela
          FROM bolsa_familia.pagamentos_por_uf
         WHERE uf = ?
    """,
    # Só o valor, para a agregação. Ainda assim varre a partição inteira.
    "valores_por_uf": """
        SELECT valor_parcela
          FROM bolsa_familia.pagamentos_por_uf
         WHERE uf = ?
    """,
    # Uma linha por partição, para montar o catálogo de municípios.
    "nome_municipio": """
        SELECT nm_municipio
          FROM bolsa_familia.pagamentos_por_municipio
         WHERE uf = ? AND cd_municipio = ?
         LIMIT 1
    """,
}

DISTINCT_MUNICIPIOS = (
    "SELECT DISTINCT uf, cd_municipio FROM bolsa_familia.pagamentos_por_municipio"
)


class Conexao:
    """Mantém o cluster, a sessão e as consultas preparadas.

    Conecta em segundo plano, com retentativa: o container da API sobe junto com
    o do Cassandra e não deve morrer só porque chegou primeiro. Enquanto não
    conecta, `/health` responde 503 e diz o motivo.
    """

    def __init__(self) -> None:
        self._cluster: Cluster | None = None
        self.sessao: Session | None = None
        self.preparadas: dict[str, Any] = {}
        self.erro: str | None = None
        self._lock = threading.Lock()

    # -- ciclo de vida ------------------------------------------------------

    def conectar_em_background(self) -> None:
        threading.Thread(target=self._laco_de_conexao, daemon=True).start()

    def _laco_de_conexao(self) -> None:
        espera = 2
        while self.sessao is None:
            try:
                self._conectar()
                log.info("conectado ao Cassandra em %s", cfg.hosts)
                self.erro = None
            except Exception as e:  # noqa: BLE001
                self.erro = f"{type(e).__name__}: {e}"
                log.warning("Cassandra ainda indisponível (%s); nova tentativa em %ss",
                            self.erro, espera)
                time.sleep(espera)
                espera = min(espera * 2, 30)

    def _conectar(self) -> None:
        # Sem CASSANDRA_DC definido, deixamos o driver descobrir o datacenter
        # do nó a que se conectou. Fixar o nome errado é uma das formas mais
        # chatas de falhar: conecta, mas nenhuma consulta encontra réplica.
        dc = DCAwareRoundRobinPolicy(local_dc=cfg.datacenter) if cfg.datacenter \
            else DCAwareRoundRobinPolicy()
        perfil = ExecutionProfile(
            load_balancing_policy=TokenAwarePolicy(dc),
            consistency_level=ConsistencyLevel.LOCAL_ONE,
            request_timeout=cfg.timeout_consulta,
            row_factory=dict_factory,
        )
        auth = None
        import os

        if os.getenv("CASSANDRA_USER"):
            auth = PlainTextAuthProvider(
                username=os.environ["CASSANDRA_USER"],
                password=os.getenv("CASSANDRA_PASSWORD", ""),
            )

        cluster = Cluster(
            contact_points=cfg.hosts,
            port=cfg.porta,
            execution_profiles={EXEC_PROFILE_DEFAULT: perfil},
            auth_provider=auth,
            protocol_version=5,
            connect_timeout=10,
        )
        sessao = cluster.connect(cfg.keyspace)

        preparadas = {nome: sessao.prepare(cql) for nome, cql in CONSULTAS.items()}

        with self._lock:
            self._cluster = cluster
            self.sessao = sessao
            self.preparadas = preparadas

    def fechar(self) -> None:
        if self._cluster is not None:
            self._cluster.shutdown()

    # -- uso ----------------------------------------------------------------

    @property
    def pronta(self) -> bool:
        return self.sessao is not None

    def tabelas(self) -> list[str]:
        if not self.pronta:
            return []
        linhas = self.sessao.execute(
            "SELECT table_name FROM system_schema.tables WHERE keyspace_name = %s",
            (cfg.keyspace,),
        )
        return sorted(l["table_name"] for l in linhas)

    def pagina(
        self,
        consulta: str,
        parametros: tuple,
        tamanho: int,
        cursor: bytes | None = None,
        timeout: float | None = None,
    ):
        """Executa uma consulta preparada devolvendo UMA página de resultados.

        A paginação do Cassandra é por `paging_state` — um ponteiro opaco que o
        servidor devolve e o cliente reenvia. Não existe OFFSET. A API expõe esse
        ponteiro como `cursor`, em base64.
        """
        ligada = self.preparadas[consulta].bind(parametros)
        ligada.fetch_size = tamanho
        return self.sessao.execute(
            ligada,
            paging_state=cursor,
            timeout=timeout or cfg.timeout_consulta,
        )


conexao = Conexao()
