"""Testes de fumaça, sem Cassandra.

Cobrem o que não depende do banco: formato dos erros, formatação das respostas,
busca no catálogo e o contrato das rotas. As consultas reais são exercitadas
pelo `scripts/check.sh` com o ambiente no ar.

    pytest -q
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.catalogo import catalogo, normalizar
from app.db import conexao
from app.main import app
from app.schemas import Pagamento, formatar_brl, formatar_competencia

cliente = TestClient(app)


# -- formatação --------------------------------------------------------------


@pytest.mark.parametrize(
    "valor,esperado",
    [
        (Decimal(600), "R$ 600,00"),
        (Decimal("1234.5"), "R$ 1.234,50"),
        (Decimal(0), "R$ 0,00"),
        (None, "R$ 0,00"),
    ],
)
def test_formata_moeda(valor, esperado):
    assert formatar_brl(valor) == esperado


@pytest.mark.parametrize(
    "aaaamm,esperado",
    [(202603, "março/2026"), (202512, "dezembro/2025"), (None, ""), (209999, "209999")],
)
def test_formata_competencia(aaaamm, esperado):
    assert formatar_competencia(aaaamm) == esperado


def test_pagamento_traz_campos_redundantes():
    p = Pagamento.de_linha(
        {
            "nis": "12345678901",
            "nome": "FULANA DE TAL",
            "uf": "BA",
            "cd_municipio": "3849",
            "nm_municipio": "SALVADOR",
            "mes_competencia": 202603,
            "mes_referencia": 202602,
            "valor_parcela": Decimal("600.00"),
        }
    )
    assert p.valor_parcela == 600.0
    assert p.valor_parcela_brl == "R$ 600,00"
    assert p.mes_referencia_texto == "fevereiro/2026"


# -- catálogo ----------------------------------------------------------------


def test_normalizar_tira_acento_e_caixa():
    assert normalizar("São Paulo") == "sao paulo"
    assert normalizar("  ITABUNA ") == "itabuna"


def test_busca_prioriza_exato_depois_prefixo(monkeypatch):
    itens = [
        {"uf": "BA", "cd_municipio": "1", "nm_municipio": "SALVADOR"},
        {"uf": "BA", "cd_municipio": "2", "nm_municipio": "SALVADOR DO SUL"},
        {"uf": "RS", "cd_municipio": "3", "nm_municipio": "SALVADOR DAS MISSOES"},
        {"uf": "MG", "cd_municipio": "4", "nm_municipio": "SAO SALVADOR"},
    ]
    monkeypatch.setattr(catalogo, "itens", itens)
    nomes = [i["nm_municipio"] for i in catalogo.buscar("salvador", None, 10)]
    assert nomes[0] == "SALVADOR"
    assert nomes[-1] == "SAO SALVADOR"

    so_ba = catalogo.buscar("salvador", "ba", 10)
    assert {i["uf"] for i in so_ba} == {"BA"}


# -- contrato das rotas ------------------------------------------------------


def test_busca_por_nome_devolve_501_explicativo():
    r = cliente.get("/beneficiarios/busca", params={"nome": "Maria"})
    assert r.status_code == 501
    corpo = r.json()
    assert corpo["erro"] == "consulta_nao_suportada"
    # o corpo precisa dizer o que fazer em seguida — é isso que o modelo lê
    assert "NIS" in corpo["sugestao"]
    assert "Maria" in corpo["mensagem"]


def test_erro_tem_sempre_os_mesmos_campos():
    r = cliente.get("/beneficiarios/12345/pagamentos")
    assert r.status_code in (503, 404)
    corpo = r.json()
    assert set(corpo) >= {"erro", "mensagem"}
    assert "detail" not in corpo


def test_parametro_invalido_vira_frase():
    r = cliente.get("/beneficiarios/12345/pagamentos", params={"limit": "abacaxi"})
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["erro"] == "parametro_invalido"
    assert isinstance(corpo["mensagem"], str)


def test_health_responde_503_sem_cassandra():
    r = cliente.get("/health")
    assert r.status_code == 503
    corpo = r.json()
    assert corpo["status"] == "iniciando"
    assert corpo["cassandra"] == "indisponível"


def test_catalogo_indisponivel_explica_o_motivo(monkeypatch):
    monkeypatch.setattr(catalogo, "status", "construindo")
    r = cliente.get("/municipios", params={"nome": "salvador"})
    assert r.status_code == 503
    assert "catálogo" in r.json()["mensagem"].lower()


# -- consulta com Cassandra falso --------------------------------------------


class ResultadoFalso:
    def __init__(self, linhas):
        self.current_rows = linhas
        self.paging_state = None


def test_pagamentos_do_beneficiario_soma_e_formata(monkeypatch):
    linhas = [
        {
            "nis": "99", "nome": "FULANA", "cpf": "***", "uf": "BA",
            "cd_municipio": "3849", "nm_municipio": "SALVADOR",
            "mes_competencia": 202603, "mes_referencia": 202603,
            "valor_parcela": Decimal("600.00"),
        },
        {
            "nis": "99", "nome": "FULANA", "cpf": "***", "uf": "BA",
            "cd_municipio": "3849", "nm_municipio": "SALVADOR",
            "mes_competencia": 202603, "mes_referencia": 202602,
            "valor_parcela": Decimal("750.50"),
        },
    ]
    monkeypatch.setattr(type(conexao), "pronta", property(lambda self: True))
    monkeypatch.setattr(conexao, "pagina", lambda *a, **k: ResultadoFalso(linhas))

    r = cliente.get("/beneficiarios/99/pagamentos")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["parcelas"] == 2
    assert corpo["total_recebido_brl"] == "R$ 1.350,50"
    assert corpo["pagamentos"][1]["mes_referencia_texto"] == "fevereiro/2026"


def test_auth_mode_titular_bloqueia_nis_de_terceiro(monkeypatch):
    import dataclasses

    from app.routers import beneficiarios as rota

    monkeypatch.setattr(type(conexao), "pronta", property(lambda self: True))
    monkeypatch.setattr(rota, "cfg", dataclasses.replace(rota.cfg, auth_mode="titular"))

    r = cliente.get("/beneficiarios/99/pagamentos", headers={"X-NIS-Titular": "11"})
    assert r.status_code == 403
    assert r.json()["erro"] == "nao_autorizado"
