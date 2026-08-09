"""Utilidades compartilhadas pelos routers."""

from __future__ import annotations

import base64

from .config import cfg
from .db import conexao
from .erros import ErroApi, indisponivel


def exigir_conexao() -> None:
    if not conexao.pronta:
        raise indisponivel(
            "A API ainda não conseguiu se conectar ao Cassandra.",
            "Aguarde alguns segundos e tente de novo. Se persistir, verifique se o "
            "container do banco está no ar com `docker compose ps`.",
        )


def limite_valido(limite: int) -> int:
    if limite < 1:
        raise ErroApi(
            422, "parametro_invalido", "O parâmetro `limit` precisa ser no mínimo 1."
        )
    return min(limite, cfg.pagina_maxima)


def codificar_cursor(estado: bytes | None) -> str | None:
    if not estado:
        return None
    return base64.urlsafe_b64encode(estado).decode("ascii")


def decodificar_cursor(cursor: str | None) -> bytes | None:
    if not cursor:
        return None
    try:
        return base64.urlsafe_b64decode(cursor.encode("ascii"))
    except Exception:  # noqa: BLE001
        raise ErroApi(
            422,
            "cursor_invalido",
            "O `cursor` enviado não é válido.",
            "Cursores vêm no campo `cursor` da resposta anterior e não devem ser "
            "montados à mão. Para recomeçar do início, omita o parâmetro.",
        ) from None
