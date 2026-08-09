"""Modelos de resposta.

Duas decisões deliberadas, pensadas para consumo por LLM:

1. `valor_parcela` sai como número **e** como `valor_parcela_brl` já formatado.
   Modelo que formata moeda sozinho erra centavos e separador; modelo que copia
   uma string pronta, não.

2. `mes_referencia` sai como inteiro (202603, como está no banco) **e** como
   `mes_referencia_texto` ("março/2026"). Mesma razão.

Redundância na resposta custa alguns tokens e evita uma classe inteira de erro.
É uma troca que quase sempre compensa em API voltada a agente.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def formatar_brl(valor: Decimal | float | None) -> str:
    if valor is None:
        return "R$ 0,00"
    inteiro = f"{Decimal(valor):,.2f}"
    return "R$ " + inteiro.replace(",", "@").replace(".", ",").replace("@", ".")


def formatar_competencia(aaaamm: int | None) -> str:
    if not aaaamm:
        return ""
    ano, mes = divmod(int(aaaamm), 100)
    if not 1 <= mes <= 12:
        return str(aaaamm)
    return f"{MESES[mes - 1]}/{ano}"


class Pagamento(BaseModel):
    nis: str = Field(description="Número de Identificação Social do beneficiário.")
    nome: str | None = Field(default=None, description="Nome do beneficiário.")
    cpf: str | None = Field(default=None, description="CPF, parcialmente mascarado na origem.")
    uf: str | None = Field(default=None, description="Sigla da unidade federativa.")
    cd_municipio: str | None = Field(default=None, description="Código do município.")
    nm_municipio: str | None = Field(default=None, description="Nome do município.")
    mes_competencia: int | None = Field(
        default=None, description="Mês em que o pagamento foi efetuado, no formato AAAAMM."
    )
    mes_referencia: int | None = Field(
        default=None,
        description="Mês a que a parcela se refere, no formato AAAAMM. "
        "Difere da competência nos pagamentos retroativos.",
    )
    mes_referencia_texto: str = Field(
        default="", description="O mês de referência por extenso, ex.: 'março/2026'."
    )
    valor_parcela: float = Field(description="Valor da parcela em reais.")
    valor_parcela_brl: str = Field(
        default="", description="O mesmo valor já formatado, ex.: 'R$ 600,00'."
    )

    @classmethod
    def de_linha(cls, linha: dict) -> Pagamento:
        valor = linha.get("valor_parcela")
        return cls(
            nis=linha.get("nis") or "",
            nome=linha.get("nome"),
            cpf=linha.get("cpf"),
            uf=linha.get("uf"),
            cd_municipio=linha.get("cd_municipio"),
            nm_municipio=linha.get("nm_municipio"),
            mes_competencia=linha.get("mes_competencia"),
            mes_referencia=linha.get("mes_referencia"),
            mes_referencia_texto=formatar_competencia(linha.get("mes_referencia")),
            valor_parcela=float(valor) if valor is not None else 0.0,
            valor_parcela_brl=formatar_brl(valor),
        )


class PaginaPagamentos(BaseModel):
    total_retornado: int = Field(description="Quantidade de registros nesta página.")
    cursor: str | None = Field(
        default=None,
        description="Ponteiro para a próxima página. Reenvie no parâmetro `cursor` "
        "para continuar. Quando vem nulo, não há mais páginas.",
    )
    aviso: str | None = Field(
        default=None, description="Observação sobre custo ou limite desta consulta, quando houver."
    )
    pagamentos: list[Pagamento]


class ResumoBeneficiario(BaseModel):
    nis: str
    nome: str | None = None
    uf: str | None = None
    nm_municipio: str | None = None
    parcelas: int = Field(description="Quantidade de parcelas encontradas.")
    total_recebido: float
    total_recebido_brl: str
    pagamentos: list[Pagamento]


class Municipio(BaseModel):
    uf: str
    cd_municipio: str = Field(
        description="Código do município como aparece na base. É este valor que deve ser "
        "usado nos demais endpoints, não o nome."
    )
    nm_municipio: str


class ListaMunicipios(BaseModel):
    total_retornado: int
    municipios: list[Municipio]


class TotalUf(BaseModel):
    uf: str
    linhas_somadas: int
    total: float
    total_brl: str
    segundos: float
    aviso: str | None = None


class Saude(BaseModel):
    status: str
    cassandra: str
    keyspace: str | None = None
    tabelas: list[str] = []
    catalogo_municipios: str
    auth_mode: str
    detalhe: str | None = None
