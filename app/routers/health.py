"""Saúde do serviço.

O healthcheck do container aponta para cá. Ele só passa quando a conexão com o
Cassandra está de pé E o catálogo de municípios está pronto — assim o
`docker compose up -d` do laboratório só devolve o prompt quando a API está
realmente utilizável, e não apenas escutando na porta.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from ..catalogo import catalogo
from ..config import cfg
from ..db import conexao
from ..schemas import Saude

router = APIRouter(tags=["serviço"])


@router.get(
    "/health",
    summary="Estado do serviço",
    description="Diz se a API está conectada ao Cassandra e se o catálogo de "
    "municípios já foi construído. Responde 503 enquanto algo faltar.",
    response_model=Saude,
)
def saude(resposta: Response):
    conectado = conexao.pronta
    pronto = conectado and catalogo.pronto

    detalhe = None
    if not conectado:
        detalhe = conexao.erro or "conectando ao Cassandra"
    elif not catalogo.pronto:
        detalhe = (
            f"catálogo de municípios {catalogo.status}"
            + (f": {catalogo.erro}" if catalogo.erro else "")
        )

    if not pronto:
        resposta.status_code = 503

    return Saude(
        status="pronto" if pronto else "iniciando",
        cassandra="conectado" if conectado else "indisponível",
        keyspace=cfg.keyspace if conectado else None,
        tabelas=conexao.tabelas() if conectado else [],
        catalogo_municipios=(
            f"{len(catalogo.itens)} municípios" if catalogo.pronto else catalogo.status
        ),
        auth_mode=cfg.auth_mode,
        detalhe=detalhe,
    )
