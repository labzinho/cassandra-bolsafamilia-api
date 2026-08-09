"""Erros em formato legível por LLM.

Princípio: o corpo do erro vai ser lido por um modelo de linguagem, não por um
desenvolvedor. Então ele diz, em português, **o que aconteceu**, **por que** e
**o que fazer em seguida**. Um stack trace não ajuda o modelo a se recuperar;
uma frase como "esta consulta não existe, use o NIS" ajuda.

É por isso que toda resposta de erro desta API tem sempre os mesmos três campos.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


class ErroApi(HTTPException):
    def __init__(
        self,
        status: int,
        codigo: str,
        mensagem: str,
        sugestao: str | None = None,
        **extra: Any,
    ) -> None:
        corpo: dict[str, Any] = {"erro": codigo, "mensagem": mensagem}
        if sugestao:
            corpo["sugestao"] = sugestao
        corpo.update(extra)
        super().__init__(status_code=status, detail=corpo)


def nao_encontrado(mensagem: str, sugestao: str | None = None) -> ErroApi:
    return ErroApi(404, "nao_encontrado", mensagem, sugestao)


def nao_suportado(mensagem: str, sugestao: str | None = None) -> ErroApi:
    return ErroApi(501, "consulta_nao_suportada", mensagem, sugestao)


def indisponivel(mensagem: str, sugestao: str | None = None) -> ErroApi:
    return ErroApi(503, "servico_indisponivel", mensagem, sugestao)


def tempo_excedido(mensagem: str, sugestao: str | None = None) -> ErroApi:
    return ErroApi(504, "tempo_excedido", mensagem, sugestao)


def nao_autorizado(mensagem: str, sugestao: str | None = None) -> ErroApi:
    return ErroApi(403, "nao_autorizado", mensagem, sugestao)
