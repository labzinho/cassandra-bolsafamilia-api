"""Catálogo de municípios: nome ↔ código.

Nenhuma das quatro tabelas responde "qual o código do município de Salvador?".
A partition key de `pagamentos_por_municipio` é `(uf, cd_municipio)` — para
consultá-la é preciso **já ter** o código, e o usuário nunca tem: ele digita o
nome. É o caso clássico da consulta que ninguém previu.

A saída aqui é a mesma que um sistema real adotaria: manter um catálogo à parte.
Ele é construído uma vez, no primeiro boot, em dois passos:

    1. `SELECT DISTINCT uf, cd_municipio` — varre só as chaves de partição,
       sem tocar nos dados das linhas. Devolve os ~5.571 municípios.
    2. Para cada um, uma leitura pontual com `LIMIT 1` só para pegar o nome.
       São milhares de consultas minúsculas, executadas concorrentemente.

O resultado vira um JSON em disco e o passo não se repete. Note que o catálogo
é derivado **dos próprios dados**: não importa se `cd_municipio` é código IBGE,
SIAFI ou outro — o que a base usa é o que o catálogo devolve.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import unicodedata
from pathlib import Path

from cassandra.concurrent import execute_concurrent_with_args

from .config import cfg
from .db import DISTINCT_MUNICIPIOS, conexao

log = logging.getLogger("bfapi.catalogo")


def normalizar(texto: str) -> str:
    """Sem acento, minúsculo — para 'Sao Paulo' encontrar 'São Paulo'."""
    sem_acento = unicodedata.normalize("NFKD", (texto or "").strip().lower())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


class Catalogo:
    def __init__(self) -> None:
        self.itens: list[dict] = []
        self.status: str = "nao_iniciado"
        self.erro: str | None = None
        self._indice: dict[tuple[str, str], dict] = {}

    # -- construção ---------------------------------------------------------

    def iniciar_em_background(self) -> None:
        threading.Thread(target=self._preparar, daemon=True).start()

    def _preparar(self) -> None:
        caminho = Path(cfg.catalogo_cache)
        if caminho.exists():
            try:
                self._carregar(json.loads(caminho.read_text(encoding="utf-8")))
                self.status = "pronto"
                log.info("catálogo carregado do cache: %d municípios", len(self.itens))
                return
            except Exception as e:  # noqa: BLE001
                log.warning("cache do catálogo ilegível (%s); vou reconstruir", e)

        while not conexao.pronta:
            time.sleep(2)

        self.status = "construindo"
        inicio = time.perf_counter()
        try:
            itens = self._construir()
        except Exception as e:  # noqa: BLE001
            self.status = "erro"
            self.erro = f"{type(e).__name__}: {e}"
            log.error("falha ao construir o catálogo: %s", self.erro)
            return

        self._carregar(itens)
        self.status = "pronto"
        log.info(
            "catálogo construído: %d municípios em %.1fs",
            len(self.itens),
            time.perf_counter() - inicio,
        )

        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text(
                json.dumps(itens, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except OSError as e:
            log.warning("não consegui gravar o cache do catálogo: %s", e)

    def _construir(self) -> list[dict]:
        # Passo 1 — chaves de partição.
        chaves = [
            (linha["uf"], linha["cd_municipio"])
            for linha in conexao.sessao.execute(DISTINCT_MUNICIPIOS, timeout=120)
        ]
        log.info("catálogo: %d partições encontradas, buscando os nomes", len(chaves))

        # Passo 2 — o nome de cada uma, concorrentemente.
        resultados = execute_concurrent_with_args(
            conexao.sessao,
            conexao.preparadas["nome_municipio"],
            chaves,
            concurrency=cfg.catalogo_concorrencia,
            raise_on_first_error=False,
        )

        itens: list[dict] = []
        for (uf, codigo), (ok, resultado) in zip(chaves, resultados):
            nome = ""
            if ok:
                linhas = list(resultado)
                if linhas:
                    nome = linhas[0].get("nm_municipio") or ""
            itens.append({"uf": uf, "cd_municipio": codigo, "nm_municipio": nome})

        itens.sort(key=lambda i: (i["uf"], i["nm_municipio"]))
        return itens

    def _carregar(self, itens: list[dict]) -> None:
        self.itens = itens
        self._indice = {(i["uf"], i["cd_municipio"]): i for i in itens}

    # -- consulta -----------------------------------------------------------

    @property
    def pronto(self) -> bool:
        return self.status == "pronto"

    def buscar(self, nome: str | None, uf: str | None, limite: int) -> list[dict]:
        alvo = normalizar(nome or "")
        sigla = (uf or "").strip().upper()

        candidatos = [i for i in self.itens if not sigla or i["uf"] == sigla]
        if not alvo:
            return candidatos[:limite]

        exatos = [i for i in candidatos if normalizar(i["nm_municipio"]) == alvo]
        comeca = [
            i
            for i in candidatos
            if i not in exatos and normalizar(i["nm_municipio"]).startswith(alvo)
        ]
        contem = [
            i
            for i in candidatos
            if i not in exatos and i not in comeca and alvo in normalizar(i["nm_municipio"])
        ]
        return (exatos + comeca + contem)[:limite]

    def por_codigo(self, uf: str, codigo: str) -> dict | None:
        return self._indice.get((uf.upper(), codigo))


catalogo = Catalogo()
