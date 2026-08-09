#!/usr/bin/env bash
# Verifica se o ambiente do laboratório está pronto.
# Diz o que está faltando, em vez de deixar o aluno adivinhar.

API="${API:-http://localhost:8000}"
ok=0

echo "Containers"
if docker ps --format '{{.Names}}' | grep -q '^cassandra-bolsafamilia$'; then
  echo "  ✓ cassandra-bolsafamilia no ar"
else
  echo "  ✗ cassandra-bolsafamilia não está rodando — rode: docker compose up -d"
  ok=1
fi
if docker ps --format '{{.Names}}' | grep -q '^bolsafamilia-api$'; then
  echo "  ✓ bolsafamilia-api no ar"
else
  echo "  ✗ bolsafamilia-api não está rodando — rode: docker compose up -d"
  ok=1
fi

echo
echo "API"
saude=$(curl -sS --max-time 5 "$API/health" 2>/dev/null)
if [ -z "$saude" ]; then
  echo "  ✗ $API não respondeu"
  ok=1
else
  status=$(echo "$saude" | grep -o '"status":"[^"]*"' | cut -d'"' -f4)
  cass=$(echo "$saude" | grep -o '"cassandra":"[^"]*"' | cut -d'"' -f4)
  cat_=$(echo "$saude" | grep -o '"catalogo_municipios":"[^"]*"' | cut -d'"' -f4)
  echo "  · status ............. $status"
  echo "  · cassandra .......... $cass"
  echo "  · catálogo ........... $cat_"
  [ "$status" = "pronto" ] || ok=1
fi

echo
echo "Dados"
amostra=$(curl -sS --max-time 10 "$API/municipios?nome=salvador&uf=BA&limit=1" 2>/dev/null)
if echo "$amostra" | grep -q '"cd_municipio"'; then
  echo "  ✓ catálogo respondendo: $(echo "$amostra" | grep -o '"nm_municipio":"[^"]*"' | head -1 | cut -d'"' -f4)"
else
  echo "  ! catálogo ainda não respondeu — ele é construído no primeiro boot e leva ~1 min"
  ok=1
fi

echo
echo "Resultado"
if [ "$ok" = "0" ]; then
  echo "  Ambiente pronto.  Documentação: $API/docs"
else
  echo "  Ambiente incompleto. Veja os itens marcados acima."
  echo "  Se acabou de subir, aguarde: o Cassandra leva ~1 min e o catálogo outro tanto."
fi
exit "$ok"
