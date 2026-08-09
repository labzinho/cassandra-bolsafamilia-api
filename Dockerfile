FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# libev acelera o driver do Cassandra; curl serve ao healthcheck do compose.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl libev4 \
 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir \
      "fastapi>=0.115" "uvicorn[standard]>=0.32" \
      "cassandra-driver>=3.29" "pydantic>=2.9"

COPY app ./app

# O catálogo de municípios é construído no primeiro boot, a partir dos próprios
# dados, e cacheado aqui. Monte um volume neste caminho para não reconstruir a
# cada recriação do container.
RUN mkdir -p /app/cache
VOLUME ["/app/cache"]

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=30 \
  CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
