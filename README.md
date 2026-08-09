# API Bolsa Família sobre Cassandra

Author: Prof. Barbosa<br>
Contact: infobarbosa@gmail.com<br>
Github: [infobarbosa](https://github.com/infobarbosa)

API de consulta aos pagamentos do Programa Bolsa Família, servida a partir de
[cassandra-bolsafamilia-preloaded](https://github.com/infobarbosa/cassandra-bolsafamilia-preloaded).

Ela é **peça de ambiente** de um laboratório de agentes LLM: o aluno não a
constrói, ele a consome. Sobe junto com o banco em um `docker compose up -d` e
existe para que o agente tenha o que consultar.

---

## Subindo

```sh
docker compose up -d

```

```
 Container cassandra-bolsafamilia  Created
 Container cassandra-bolsafamilia  Healthy
 Container bolsafamilia-api        Started
```

O `Healthy` leva cerca de 20 segundos. Depois disso a API constrói o catálogo
de municípios no primeiro boot — outros ~10 segundos, com milhares de leituras
pontuais correndo concorrentes. Acompanhe:

```sh
docker compose logs -f api

```

```
bolsafamilia-api | INFO bfapi.db · conectado ao Cassandra em ['cassandra']
bolsafamilia-api | INFO bfapi.catalogo · catálogo: 5571 partições encontradas, buscando os nomes
bolsafamilia-api | INFO bfapi.catalogo · catálogo construído: 5571 municípios em 10.4s
```

Verificando:

```sh
bash scripts/check.sh

```

```
Containers
  ✓ cassandra-bolsafamilia no ar
  ✓ bolsafamilia-api no ar

API
  · status ............. pronto
  · cassandra .......... conectado
  · catálogo ........... 5571 municípios

Dados
  ✓ catálogo respondendo: SALVADOR

Resultado
  Ambiente pronto.  Documentação: http://localhost:8000/docs
```

Documentação interativa em <http://localhost:8000/docs>.

> **Mac com Apple Silicon.** A imagem `cassandra-bolsafamilia-preloaded` só é
> publicada para `amd64`, então o compose a roda emulada (`platform: linux/amd64`).
> Funciona, mas fica mais lenta — ative *Settings › General › Use Rosetta for
> x86_64/amd64 emulation* no Docker Desktop para reduzir a penalidade. A imagem
> desta API é multi-arquitetura e roda nativa.

---

## Rotas

| Rota | Tabela de origem | Responde |
|---|---|---|
| `GET /beneficiarios/{nis}/pagamentos` | `pagamentos_por_nis` | parcelas de uma pessoa, da mais recente para a mais antiga |
| `GET /beneficiarios/busca?nome=` | — | **501**, com a explicação de por que não existe |
| `GET /municipios?nome=&uf=` | catálogo derivado | nome do município → código |
| `GET /municipios/{uf}/{cd}/beneficiarios` | `pagamentos_por_municipio` | pagamentos de um município, paginados |
| `GET /municipios/{uf}/{cd}/maiores-pagamentos` | `pagamentos_por_municipio_valor` | as maiores parcelas, sem custo de ordenação |
| `GET /ufs/{uf}/pagamentos` ⚠️ | `pagamentos_por_uf` | amostra de um estado, com aviso |
| `GET /ufs/{uf}/total` ⚠️ | `pagamentos_por_uf` | soma do estado — **falha nas UFs grandes** |
| `GET /health` | — | estado do serviço |

Uma rota por padrão de acesso, uma consulta preparada por rota. Não há CQL
dinâmico, não há `ALLOW FILTERING`: a API só sabe fazer o que o modelo de dados
foi desenhado para responder.

### Exemplos

A rota central do laboratório — "quanto o NIS *tal* recebeu?". Este NIS tem
quatro parcelas: a competência 2026-03 liquidou também três retroativos, e o
total soma as quatro:

```sh
curl -s "http://localhost:8000/beneficiarios/12845615657/pagamentos" \
  | jq '{nis, nome, parcelas, total_recebido_brl, meses: [.pagamentos[].mes_referencia_texto]}'

```

```json
{
  "nis": "12845615657",
  "nome": "GELCIMAR BARROSO DE LIMA",
  "parcelas": 4,
  "total_recebido_brl": "R$ 3.000,00",
  "meses": ["março/2026", "fevereiro/2026", "janeiro/2026", "dezembro/2025"]
}
```

Do nome ao código ao pagamento, que é o encadeamento que um agente precisa fazer:

```sh
curl -s "http://localhost:8000/municipios?nome=salvador&uf=BA" | jq

```

```json
{
  "total_retornado": 1,
  "municipios": [
    { "uf": "BA", "cd_municipio": "3849", "nm_municipio": "SALVADOR" }
  ]
}
```

```sh
curl -s "http://localhost:8000/municipios/BA/3849/maiores-pagamentos?limit=3" | jq

```

O contraste que o laboratório explora — a mesma pergunta em dois estados:

```sh
curl -s "http://localhost:8000/ufs/RR/total" | jq   # responde
curl -s "http://localhost:8000/ufs/BA/total" | jq   # 504

```

---

## Três decisões de projeto

Esta API foi escrita para ser consumida por um **modelo de linguagem**, não por
um front-end. Isso muda o desenho em três pontos, e os três são material de aula.

**As descrições do OpenAPI dizem *quando usar*, não só o que retorna.** Elas são
o material de origem das tools do agente — o aluno vai copiá-las. Compare a
descrição de `/municipios` com a de uma API comum: ela instrui a chamar essa
rota primeiro, e a perguntar ao usuário quando houver ambiguidade.

**Os erros explicam o próximo passo.** Todo erro tem a mesma forma:

```json
{
  "erro": "consulta_nao_suportada",
  "mensagem": "Não é possível localizar um beneficiário pelo nome...",
  "sugestao": "Peça ao usuário o NIS e consulte GET /beneficiarios/{nis}/pagamentos..."
}
```

Um stack trace não ajuda o modelo a se recuperar; uma frase em português ajuda.

**As respostas trazem valores já formatados.** Além de `valor_parcela: 600.0`,
vem `valor_parcela_brl: "R$ 600,00"`; além de `mes_referencia: 202603`, vem
`"março/2026"`. Custa alguns tokens e elimina uma classe inteira de erro de
apresentação.

---

## O catálogo de municípios

Nenhuma das quatro tabelas responde *"qual o código de Salvador?"* — a partition
key é `(uf, cd_municipio)`, então é preciso **já ter** o código, e o usuário só
tem o nome.

A API resolve isso construindo um catálogo no primeiro boot, em dois passos:
`SELECT DISTINCT uf, cd_municipio` (varre só as chaves de partição) e, para cada
uma, uma leitura pontual com `LIMIT 1` para pegar o nome — milhares de consultas
minúsculas, concorrentes. O resultado é cacheado em volume.

Ele é derivado **dos próprios dados**, então não importa se `cd_municipio` é
código IBGE, SIAFI ou outro: o que a base usa é o que o catálogo devolve.

---

## Variáveis de ambiente

| Variável | Padrão | Para quê |
|---|---|---|
| `CASSANDRA_HOSTS` | `cassandra` | lista separada por vírgula |
| `CASSANDRA_PORT` | `9042` | |
| `CASSANDRA_KEYSPACE` | `bolsa_familia` | |
| `CASSANDRA_DC` | *(vazio)* | em branco, o driver descobre o datacenter do nó; só defina em cluster multi-DC |
| `AUTH_MODE` | `aberto` | `titular` exige o header `X-NIS-Titular` e devolve 403 para outro NIS |
| `TIMEOUT_CONSULTA` | `10` | segundos |
| `TIMEOUT_AGREGACAO` | `3` | segundos, para `/ufs/{uf}/total`; curto de propósito, para as UFs grandes estourarem |
| `PAGINA_PADRAO` / `PAGINA_MAXIMA` | `20` / `200` | |
| `CATALOGO_CACHE` | `/app/cache/municipios.json` | |

`AUTH_MODE` fica em `aberto` durante todo o laboratório. A base é pública e não
tem fronteira de autorização — qualquer um consulta qualquer NIS. O modo
`titular` existe para a parte do tutorial em que a pergunta *"quem autorizou
você a ver esse NIS?"* precisa de uma demonstração, e é lá que fica visível que
essa checagem mora **na API**, nunca no prompt e nunca na tool do agente.

---

## Desenvolvimento

```sh
make build     # imagem local
make dev       # sem container, exige Cassandra em localhost:9042
make clean     # derruba tudo e apaga o cache do catálogo
make help      # o resto

```

Publicação em `ghcr.io/infobarbosa/cassandra-bolsafamilia-api` pelo workflow
`.github/workflows/publish.yml`, a cada push em `main` e a cada tag `v*`.

---

## Sobre os dados

Dados públicos de pagamentos do Bolsa Família, do Portal da Transparência,
competência 2026-03. Nomes e NIS são de pessoas reais, e é por isso que a base é
pública — mas vale a consciência de que a API não impõe nenhuma restrição de
acesso por padrão. Esta API é material didático e não deve ser exposta na
internet.

Ela **não** responde sobre regras de adesão, valores de benefício ou
condicionalidades. Serve apenas dados de pagamento já efetuado.
