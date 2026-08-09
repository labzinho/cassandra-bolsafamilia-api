"""Consultas por município.

Três rotas que formam a cadeia mais instrutiva desta API: o usuário fala um
**nome**, as tabelas exigem um **código**, e alguém precisa fazer a tradução.
Esse alguém é o agente, encadeando duas chamadas.
"""

from __future__ import annotations

from fastapi import APIRouter, Path, Query

from ..catalogo import catalogo
from ..comum import codificar_cursor, decodificar_cursor, exigir_conexao, limite_valido
from ..db import conexao
from ..erros import indisponivel, nao_encontrado
from ..schemas import ListaMunicipios, Municipio, Pagamento, PaginaPagamentos

router = APIRouter(prefix="/municipios", tags=["municípios"])


@router.get(
    "",
    summary="Encontrar o código de um município pelo nome",
    description=(
        "Traduz o nome de um município no código usado pelas demais rotas.\n\n"
        "**Chame esta rota primeiro** sempre que o usuário mencionar um município "
        "pelo nome. As consultas de pagamento exigem `cd_municipio`, e o usuário "
        "nunca sabe esse código — ele diz 'Salvador'.\n\n"
        "A busca ignora acentos e maiúsculas. Nomes se repetem entre estados "
        "(há Bom Jesus em vários), então informe `uf` quando o usuário disser o "
        "estado. Se voltar mais de um resultado, pergunte ao usuário qual é."
    ),
    response_model=ListaMunicipios,
)
def procurar_municipio(
    nome: str | None = Query(
        default=None, description="Nome ou parte do nome, com ou sem acento."
    ),
    uf: str | None = Query(default=None, description="Sigla do estado, ex.: BA."),
    limit: int = Query(default=10, description="Máximo de municípios a retornar."),
):
    if not catalogo.pronto:
        raise indisponivel(
            f"O catálogo de municípios ainda está sendo montado (status: {catalogo.status}).",
            "Ele é construído a partir dos próprios dados no primeiro boot e leva "
            "cerca de um minuto. Tente de novo em instantes.",
        )

    achados = catalogo.buscar(nome, uf, limite_valido(limit))
    if not achados:
        raise nao_encontrado(
            f"Nenhum município encontrado para '{nome or ''}'"
            + (f" em {uf.upper()}." if uf else "."),
            "Confirme a grafia com o usuário, ou tente sem informar a UF.",
        )

    return ListaMunicipios(
        total_retornado=len(achados),
        municipios=[Municipio(**a) for a in achados],
    )


@router.get(
    "/{uf}/{cd_municipio}/beneficiarios",
    summary="Pagamentos de um município",
    description=(
        "Lista os pagamentos de um município, ordenados por NIS.\n\n"
        "Exige o **código** do município, não o nome — obtenha-o antes em "
        "GET /municipios.\n\n"
        "Municípios grandes têm centenas de milhares de registros, então a "
        "resposta é paginada: use o `cursor` devolvido para pedir a próxima "
        "página. Não tente percorrer todas as páginas para somar valores; para "
        "totais, prefira uma pergunta mais específica."
    ),
    response_model=PaginaPagamentos,
)
def pagamentos_do_municipio(
    uf: str = Path(description="Sigla do estado, ex.: BA."),
    cd_municipio: str = Path(description="Código do município, obtido em GET /municipios."),
    limit: int = Query(default=20, description="Registros por página."),
    cursor: str | None = Query(default=None, description="Cursor da página anterior."),
):
    exigir_conexao()
    limite = limite_valido(limit)

    resultado = conexao.pagina(
        "pagamentos_por_municipio",
        (uf.upper(), cd_municipio),
        tamanho=limite,
        cursor=decodificar_cursor(cursor),
    )
    linhas = list(resultado.current_rows)

    if not linhas and cursor is None:
        raise nao_encontrado(
            f"Nenhum pagamento encontrado para o município {cd_municipio} em {uf.upper()}.",
            "Confirme o código em GET /municipios?nome=...&uf=...",
        )

    return PaginaPagamentos(
        total_retornado=len(linhas),
        cursor=codificar_cursor(resultado.paging_state),
        pagamentos=[Pagamento.de_linha(l) for l in linhas],
    )


@router.get(
    "/{uf}/{cd_municipio}/maiores-pagamentos",
    summary="Maiores parcelas de um município",
    description=(
        "Devolve as maiores parcelas pagas em um município, da maior para a menor.\n\n"
        "Exige o **código** do município — obtenha-o antes em GET /municipios.\n\n"
        "Esta é a consulta mais barata da API, apesar de parecer a mais cara: a "
        "tabela de origem já guarda as linhas ordenadas por valor decrescente "
        "dentro da partição, então o 'top N' é só ler as N primeiras. Não há "
        "ordenação em tempo de consulta."
    ),
    response_model=PaginaPagamentos,
)
def maiores_pagamentos(
    uf: str = Path(description="Sigla do estado, ex.: BA."),
    cd_municipio: str = Path(description="Código do município, obtido em GET /municipios."),
    limit: int = Query(default=10, description="Quantidade de parcelas a retornar."),
):
    exigir_conexao()
    limite = limite_valido(limit)

    resultado = conexao.pagina(
        "maiores_por_municipio", (uf.upper(), cd_municipio), tamanho=limite
    )
    linhas = list(resultado.current_rows)

    if not linhas:
        raise nao_encontrado(
            f"Nenhum pagamento encontrado para o município {cd_municipio} em {uf.upper()}.",
            "Confirme o código em GET /municipios?nome=...&uf=...",
        )

    return PaginaPagamentos(
        total_retornado=len(linhas),
        cursor=None,
        pagamentos=[Pagamento.de_linha(l) for l in linhas],
    )
