"""Configuração da API, toda por variável de ambiente.

Nada aqui tem valor de produção: esta API existe para servir um laboratório de
ensino, roda contra um Cassandra de nó único e serve dados públicos.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _lista(nome: str, padrao: str) -> list[str]:
    return [p.strip() for p in os.getenv(nome, padrao).split(",") if p.strip()]


@dataclass(frozen=True)
class Config:
    # Conexão
    hosts: list[str] = field(default_factory=lambda: _lista("CASSANDRA_HOSTS", "cassandra"))
    porta: int = int(os.getenv("CASSANDRA_PORT", "9042"))
    keyspace: str = os.getenv("CASSANDRA_KEYSPACE", "bolsa_familia")
    # Em branco = deixa o driver descobrir o datacenter do nó ao conectar.
    # Definir isso só é necessário em cluster com mais de um datacenter, e
    # errar o nome é uma das formas mais chatas de não conseguir conectar.
    datacenter: str = os.getenv("CASSANDRA_DC", "")

    # Tempos
    timeout_consulta: float = float(os.getenv("TIMEOUT_CONSULTA", "10"))
    # Curto de propósito: a agregação por UF varre partições de milhões de
    # linhas e DEVE estourar nas UFs grandes. Ver routers/ufs.py.
    # Calibrado sob emulação (Apple Silicon/Rosetta): RR (~74k linhas) soma em
    # ~0,3s; as UFs populosas passam de 4s e os gigantes BA/SP de ~7s. 3s deixa
    # os estados pequenos totalizarem e faz os grandes estourarem com folga —
    # sem intermitência quando a máquina está sob carga.
    timeout_agregacao: float = float(os.getenv("TIMEOUT_AGREGACAO", "3"))

    # Paginação
    pagina_padrao: int = int(os.getenv("PAGINA_PADRAO", "20"))
    pagina_maxima: int = int(os.getenv("PAGINA_MAXIMA", "200"))

    # Catálogo de municípios (derivado dos próprios dados no primeiro boot)
    catalogo_cache: str = os.getenv("CATALOGO_CACHE", "/app/cache/municipios.json")
    catalogo_concorrencia: int = int(os.getenv("CATALOGO_CONCORRENCIA", "64"))

    # Autorização.
    #   "aberto"  → qualquer NIS pode ser consultado (padrão do laboratório)
    #   "titular" → exige o header X-NIS-Titular e devolve 403 para outro NIS
    # Fica em "aberto" até a Parte II do tutorial, quando a pergunta
    # "quem autorizou você a ver esse NIS?" precisa de uma demonstração.
    auth_mode: str = os.getenv("AUTH_MODE", "aberto").lower()

    @property
    def exige_titular(self) -> bool:
        return self.auth_mode == "titular"


cfg = Config()
