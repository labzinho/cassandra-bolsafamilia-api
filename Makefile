IMAGEM ?= ghcr.io/infobarbosa/cassandra-bolsafamilia-api
TAG    ?= 1.0.0

.DEFAULT_GOAL := help

help: ## Mostra os comandos disponíveis
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

up: ## Sobe Cassandra + API
	docker compose up -d

down: ## Derruba tudo, preservando volumes
	docker compose down

clean: ## Derruba tudo e apaga volumes (força reconstrução do catálogo)
	docker compose down -v

logs: ## Acompanha os logs da API
	docker compose logs -f api

check: ## Verifica se o ambiente está pronto
	@bash scripts/check.sh

build: ## Constrói a imagem local
	docker build -t $(IMAGEM):$(TAG) -t $(IMAGEM):latest .

push: build ## Publica no ghcr.io
	docker push $(IMAGEM):$(TAG)
	docker push $(IMAGEM):latest

dev: ## Roda a API local, sem container (exige Cassandra em localhost:9042)
	CASSANDRA_HOSTS=localhost CATALOGO_CACHE=./cache/municipios.json \
	  uvicorn app.main:app --reload

fmt: ## Formata e corrige lint
	uvx ruff format . && uvx ruff check --fix .

.PHONY: help up down clean logs check build push dev fmt
