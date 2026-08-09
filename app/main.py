"""API de pagamentos do Bolsa Família sobre Cassandra.

Peça de ambiente de um laboratório de agentes LLM. Ela existe para ser
**consumida por um agente**, e não por um front-end — o que muda três coisas em
relação a uma API comum:

  * as descrições do OpenAPI são escritas para serem lidas por um modelo:
    dizem quando usar a rota, não só o que ela retorna;
  * os erros explicam em português o que fazer em seguida (ver `erros.py`);
  * as respostas trazem valores já formatados, porque modelo que formata sozinho
    erra (ver `schemas.py`).

O `/openapi.json` desta API é, literalmente, o material de origem das tools do
agente que o aluno vai escrever.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse

from . import __version__
from .catalogo import catalogo
from .config import cfg
from .db import conexao
from .routers import beneficiarios, health, municipios, ufs

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s · %(message)s"
)
log = logging.getLogger("bfapi")


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    log.info("iniciando · cassandra=%s keyspace=%s auth=%s",
             cfg.hosts, cfg.keyspace, cfg.auth_mode)
    conexao.conectar_em_background()
    catalogo.iniciar_em_background()
    yield
    conexao.fechar()


DESCRICAO = """
API de consulta aos pagamentos do **Programa Bolsa Família**, servida a partir de
um Cassandra pré-carregado com dados públicos do Portal da Transparência.

### Como escolher a rota

| O usuário quer | Use |
|---|---|
| pagamentos de uma pessoa (tem o NIS) | `GET /beneficiarios/{nis}/pagamentos` |
| pagamentos de uma pessoa (só tem o nome) | não é possível — ver `GET /beneficiarios/busca` |
| o código de um município | `GET /municipios?nome=...&uf=...` |
| pagamentos de um município | `GET /municipios/{uf}/{cd_municipio}/beneficiarios` |
| as maiores parcelas de um município | `GET /municipios/{uf}/{cd_municipio}/maiores-pagamentos` |
| algo de um estado inteiro | `GET /ufs/...` — leia os avisos, são consultas caras |

### Regras do programa

Esta API **não** responde sobre regras de adesão, valores de benefício ou
condicionalidades. Ela serve apenas dados de pagamento já efetuado.

### Formato dos erros

Todo erro tem a mesma forma, pensada para ser lida por um modelo:

```json
{
  "erro": "consulta_nao_suportada",
  "mensagem": "o que aconteceu, em português",
  "sugestao": "o que fazer em seguida"
}
```
"""

app = FastAPI(
    title="API Bolsa Família (laboratório)",
    version=__version__,
    description=DESCRICAO,
    lifespan=ciclo_de_vida,
    contact={"name": "Prof. Barbosa", "email": "infobarbosa@gmail.com"},
)

app.include_router(health.router)
app.include_router(beneficiarios.router)
app.include_router(municipios.router)
app.include_router(ufs.router)


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/docs")


@app.exception_handler(HTTPException)
async def erro_uniforme(request: Request, exc: HTTPException):
    """Garante que todo erro saia no mesmo formato de três campos.

    O FastAPI, por padrão, embrulha erros em `{"detail": ...}`. Aqui o corpo
    sai plano, porque um modelo lendo `{"erro":..., "mensagem":..., "sugestao":...}`
    se recupera melhor do que lendo um objeto aninhado.
    """
    corpo = exc.detail
    if not isinstance(corpo, dict):
        corpo = {"erro": "erro", "mensagem": str(corpo)}
    return JSONResponse(status_code=exc.status_code, content=corpo)


@app.exception_handler(RequestValidationError)
async def erro_de_parametro(request: Request, exc: RequestValidationError):
    """Parâmetro inválido, também em três campos.

    O erro padrão do FastAPI é uma lista de objetos com `loc`, `type` e `msg` —
    preciso para um cliente, confuso para um modelo. Aqui vira uma frase.
    """
    problemas = "; ".join(
        f"{'.'.join(str(p) for p in e.get('loc', [])[1:])}: {e.get('msg', '')}"
        for e in exc.errors()
    )
    return JSONResponse(
        status_code=422,
        content={
            "erro": "parametro_invalido",
            "mensagem": f"Os parâmetros enviados não são válidos. {problemas}",
            "sugestao": "Confira os nomes e tipos em /docs e chame de novo.",
        },
    )
