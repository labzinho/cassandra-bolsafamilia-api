"""Consultas por beneficiário.

Duas rotas, e a segunda é tão importante quanto a primeira: uma existe porque
o modelo de dados a suporta, a outra **não existe** e explica por quê.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Header, Path, Query

from ..catalogo import normalizar  # noqa: F401  (mantido por simetria de uso futuro)
from ..comum import exigir_conexao, limite_valido
from ..config import cfg
from ..db import conexao
from ..erros import nao_autorizado, nao_encontrado, nao_suportado
from ..schemas import Pagamento, ResumoBeneficiario, formatar_brl

router = APIRouter(prefix="/beneficiarios", tags=["beneficiários"])


@router.get(
    "/busca",
    summary="Buscar beneficiário por nome — NÃO SUPORTADO",
    description=(
        "Esta consulta **não existe** nesta base e sempre responde 501.\n\n"
        "O motivo é o modelo de dados: as tabelas são particionadas por NIS, por "
        "município ou por UF, e nenhuma delas é indexada por nome. Procurar por "
        "nome exigiria varrer o cluster inteiro.\n\n"
        "A rota existe justamente para responder com uma explicação em vez de um "
        "erro genérico. Se o usuário informar apenas o nome de uma pessoa, o "
        "caminho é pedir o NIS."
    ),
    status_code=501,
)
def buscar_por_nome(
    nome: str = Query(description="Nome ou parte do nome do beneficiário."),
):
    raise nao_suportado(
        f"Não é possível localizar um beneficiário pelo nome ('{nome}'). As tabelas "
        "desta base são organizadas por NIS, por município e por UF — não existe "
        "índice por nome.",
        "Peça ao usuário o NIS (Número de Identificação Social) e consulte "
        "GET /beneficiarios/{nis}/pagamentos. Se ele não souber o NIS, informe que "
        "essa informação está no Cartão do Bolsa Família, no aplicativo do programa "
        "ou no CRAS do município.",
    )


@router.get(
    "/{nis}/pagamentos",
    summary="Pagamentos de um beneficiário",
    description=(
        "Devolve as parcelas pagas a um beneficiário, da mais recente para a mais "
        "antiga, junto com o total recebido.\n\n"
        "Use quando o usuário perguntar sobre os pagamentos **de uma pessoa** e "
        "informar o NIS: quanto recebeu, em que meses, se houve retroativo.\n\n"
        "Um mesmo NIS pode ter até dez parcelas, porque pagamentos retroativos de "
        "meses anteriores são liquidados na mesma competência. Por isso a resposta "
        "distingue `mes_competencia` (quando foi pago) de `mes_referencia` (a que "
        "mês a parcela se refere)."
    ),
    response_model=ResumoBeneficiario,
    responses={404: {"description": "NIS sem pagamentos nesta base."}},
)
def pagamentos_do_beneficiario(
    nis: str = Path(description="Número de Identificação Social, apenas dígitos."),
    limit: int = Query(default=10, description="Máximo de parcelas a retornar."),
    x_nis_titular: str | None = Header(
        default=None,
        description="Usado apenas quando a API roda com AUTH_MODE=titular. "
        "Identifica de quem é a sessão.",
    ),
):
    exigir_conexao()
    limite = limite_valido(limit)
    nis = nis.strip()

    # Fronteira de autorização. Desligada no laboratório (AUTH_MODE=aberto) e
    # ligada na Parte II, quando a pergunta "quem autorizou você a ver esse NIS?"
    # precisa de demonstração. Repare que a checagem está AQUI, na API — nunca
    # no prompt e nunca na tool do agente.
    if cfg.exige_titular and (x_nis_titular or "").strip() != nis:
        raise nao_autorizado(
            "Esta sessão não tem permissão para consultar o NIS informado.",
            "Consulte apenas o NIS do titular da sessão. Informe ao usuário que "
            "dados de terceiros não podem ser acessados.",
        )

    resultado = conexao.pagina("pagamentos_por_nis", (nis,), tamanho=limite)
    linhas = list(resultado.current_rows)

    if not linhas:
        raise nao_encontrado(
            f"Nenhum pagamento encontrado para o NIS {nis}.",
            "Confirme os dígitos do NIS com o usuário. Esta base cobre apenas a "
            "competência carregada no laboratório — um NIS válido pode simplesmente "
            "não ter recebido nesse período.",
        )

    pagamentos = [Pagamento.de_linha(l) for l in linhas]
    total = sum((Decimal(str(l["valor_parcela"])) for l in linhas), Decimal(0))
    primeira = linhas[0]

    return ResumoBeneficiario(
        nis=nis,
        nome=primeira.get("nome"),
        uf=primeira.get("uf"),
        nm_municipio=primeira.get("nm_municipio"),
        parcelas=len(pagamentos),
        total_recebido=float(total),
        total_recebido_brl=formatar_brl(total),
        pagamentos=pagamentos,
    )
