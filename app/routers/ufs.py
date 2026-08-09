"""Consultas por UF — as rotas caras.

Estas duas rotas expõem de propósito a tabela `pagamentos_por_uf`, que o
`init.cql` declara como anti-pattern: 27 partições para dezenas de milhões de
linhas, com Bahia e São Paulo passando de 2 milhões cada.

Elas ficam aqui porque um agente **vai** querer chamá-las — "quanto a Bahia
recebeu?" é uma pergunta óbvia — e o que acontece quando ele chama é a aula:
o design da tool herda o design da tabela.

Repare que `/total` funciona nas UFs pequenas e estoura nas grandes. O problema
nunca foi a operação de somar; foi o tamanho da partição.
"""

from __future__ import annotations

import time
from decimal import Decimal

from fastapi import APIRouter, Path, Query

from ..comum import codificar_cursor, decodificar_cursor, exigir_conexao, limite_valido
from ..config import cfg
from ..db import conexao
from ..erros import nao_encontrado, tempo_excedido
from ..schemas import Pagamento, PaginaPagamentos, TotalUf, formatar_brl

router = APIRouter(prefix="/ufs", tags=["UFs (consultas caras)"])

AVISO_PARTICAO = (
    "Esta consulta lê uma única partição que pode ter milhões de linhas. "
    "Ela devolve uma amostra paginada, não o conjunto completo. Percorrer todas "
    "as páginas é inviável e vai estourar o contexto — se o usuário quer um "
    "número agregado, use GET /ufs/{uf}/total; se quer dados de uma cidade, use "
    "as rotas de município."
)


@router.get(
    "/{uf}/pagamentos",
    summary="Pagamentos de uma UF (consulta cara)",
    description=(
        "Amostra paginada dos pagamentos de um estado inteiro.\n\n"
        "**Prefira as rotas de município.** Um estado inteiro cabe numa única "
        "partição desta base, e as maiores passam de dois milhões de registros. "
        "Esta rota devolve as primeiras linhas e um aviso; ela não serve para "
        "levantar o conjunto completo nem para somar valores.\n\n"
        "Use apenas quando o usuário pedir explicitamente exemplos de um estado "
        "sem indicar município."
    ),
    response_model=PaginaPagamentos,
)
def pagamentos_da_uf(
    uf: str = Path(description="Sigla do estado, ex.: BA."),
    limit: int = Query(default=20, description="Registros por página."),
    cursor: str | None = Query(default=None, description="Cursor da página anterior."),
):
    exigir_conexao()
    limite = limite_valido(limit)

    resultado = conexao.pagina(
        "pagamentos_por_uf",
        (uf.upper(),),
        tamanho=limite,
        cursor=decodificar_cursor(cursor),
    )
    linhas = list(resultado.current_rows)

    if not linhas and cursor is None:
        raise nao_encontrado(
            f"Nenhum pagamento encontrado para a UF {uf.upper()}.",
            "Confirme a sigla do estado com duas letras, ex.: BA, SP, RR.",
        )

    return PaginaPagamentos(
        total_retornado=len(linhas),
        cursor=codificar_cursor(resultado.paging_state),
        aviso=AVISO_PARTICAO,
        pagamentos=[Pagamento.de_linha(l) for l in linhas],
    )


@router.get(
    "/{uf}/total",
    summary="Total pago em uma UF (pode exceder o tempo limite)",
    description=(
        "Soma o valor de todas as parcelas de um estado.\n\n"
        "**Esta consulta falha nos estados grandes.** Ela precisa ler a partição "
        "inteira, e nas UFs mais populosas isso passa de dois milhões de linhas. "
        "Nos estados pequenos ela responde em segundos.\n\n"
        "Quando ela devolver 504, não tente de novo e não tente somar página por "
        "página pela rota de pagamentos: explique ao usuário que esta base não foi "
        "modelada para totalizar um estado inteiro, e ofereça o total de um "
        "município."
    ),
    response_model=TotalUf,
    responses={504: {"description": "A partição é grande demais para ser somada."}},
)
def total_da_uf(uf: str = Path(description="Sigla do estado, ex.: RR.")):
    exigir_conexao()
    sigla = uf.upper()

    inicio = time.perf_counter()
    ligada = conexao.preparadas["valores_por_uf"].bind((sigla,))
    ligada.fetch_size = 5000

    resultado = conexao.sessao.execute(ligada, timeout=cfg.timeout_agregacao)

    total = Decimal(0)
    lidas = 0
    for linha in resultado:
        valor = linha.get("valor_parcela")
        if valor is not None:
            total += Decimal(str(valor))
        lidas += 1
        if lidas % 5000 == 0 and time.perf_counter() - inicio > cfg.timeout_agregacao:
            raise tempo_excedido(
                f"A soma das parcelas de {sigla} excedeu o tempo limite de "
                f"{cfg.timeout_agregacao:.0f}s. Foram lidas {lidas:,} linhas e a "
                "partição ainda não havia terminado.".replace(",", "."),
                "Esta base guarda cada estado em uma única partição, e as maiores "
                "têm milhões de linhas. Explique ao usuário que o total do estado "
                "não está disponível e ofereça o total de um município, com "
                "GET /municipios/{uf}/{cd_municipio}/beneficiarios.",
            )

    if lidas == 0:
        raise nao_encontrado(
            f"Nenhum pagamento encontrado para a UF {sigla}.",
            "Confirme a sigla do estado com duas letras.",
        )

    return TotalUf(
        uf=sigla,
        linhas_somadas=lidas,
        total=float(total),
        total_brl=formatar_brl(total),
        segundos=round(time.perf_counter() - inicio, 2),
        aviso=(
            "Esta soma percorreu a partição inteira do estado. Ela só terminou "
            "porque esta UF é pequena."
        ),
    )
