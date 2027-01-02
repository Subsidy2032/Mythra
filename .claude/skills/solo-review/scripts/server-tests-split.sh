#!/usr/bin/env bash
# What scripts/server-tests.sh runs (Ruff, Pyright, all of pytest but test_static_checks.py), split into parts that run
# at the same time: each in its own container, with its own database in the review copy's Postgres.
#   server-tests-split.sh [shards]        needs the copy to be up; 16 shards, or 4 in a cloud session, which has 4 cores
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); cd "$(cat "$HERE/root")" || exit 1
if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then N=4; else N=16; fi; N=${1:-$N}; OUT=$(mktemp -d "$HERE/runs/server.XXXX")
mkdir -p "$HERE/runs/testimage"; cp server/pyproject.toml "$HERE/runs/testimage/"
net=(); if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then net=(--network host --build-arg "https_proxy=$HTTPS_PROXY" --build-arg "no_proxy=$NO_PROXY"); fi
docker build "${net[@]}" -q -t mythra-review-tests -f "$HERE/server-tests.Dockerfile" "$HERE/runs/testimage" >/dev/null || exit 1
docker exec mythra-review-postgres-1 true 2>/dev/null || { echo "The copy isn't up: review-copy.sh up -d"; exit 1; }
cat > "$HERE/runs/tests.yaml" <<Y
services:
  worker: {image: mythra-review-tests}
Y
copy() { MYTHRA_DB_PORT=5444 MYTHRA_API_PORT=8010 MYTHRA_CLIENT_PORT=9753 docker compose -p mythra-review -f compose.yaml -f compose.dev.yaml -f "$HERE/runs/tests.yaml" "$@"; }
pg() { docker exec mythra-review-postgres-1 sh -c "psql -q -U \"\$POSTGRES_USER\" -d postgres -c '$1'" >/dev/null 2>&1; }
in_container() { copy run --rm --no-deps -T -w /app/server "$@"; }
started=$(date +%s)
# Every test, dealt out one by one, so the slow ones of a file are spread over the shards.
in_container worker python -m pytest -p no:cacheprovider -q --collect-only --deselect tests/test_static_checks.py 2>"$OUT/collect.err" >"$OUT/collected" \
  || { tail -30 "$OUT/collected"; echo "== FAILED: collecting"; exit 1; }
grep '::' "$OUT/collected" | awk -v n="$N" -v out="$OUT" '{ print > (out "/tests." (NR % n + 1)) }'
chmod -R a+rX "$OUT"
pids=(); names=()
in_container worker python -m ruff check --no-cache . >"$OUT/ruff.log" 2>&1 & pids+=($!); names+=(ruff)
in_container worker python -m pyright >"$OUT/pyright.log" 2>&1 & pids+=($!); names+=(pyright)
for i in $(seq "$N"); do
  pg "DROP DATABASE IF EXISTS review_test_$i"; pg "CREATE DATABASE review_test_$i"
  in_container -v "$OUT:/shards:ro" -e MYTHRA_TEST_DB_NAME=review_test_$i worker python -m pytest -p no:cacheprovider -q --durations=3 @/shards/tests.$i >"$OUT/pytest$i.log" 2>&1 &
  pids+=($!); names+=("pytest$i")
done
failed=()
for k in "${!pids[@]}"; do wait "${pids[$k]}" || failed+=("${names[$k]}"); done
for n in "${names[@]}"; do echo "$n: $(grep -vE '^\s*$' "$OUT/$n.log" | tail -1)"; done
echo "collected: $(grep -c '::' "$OUT/collected")"
echo "passed in all: $(cat "$OUT"/pytest*.log | grep -oE '[0-9]+ passed' | awk '{s+=$1} END {print s}'), in $(($(date +%s)-started))s, logs in $OUT"
# What went wrong, so its logs needn't be searched for it.
grep -hE "^(FAILED|ERROR|E  )" "$OUT"/pytest*.log | cut -c1-300 | head -40
grep -E "error:" "$OUT/pyright.log"; grep -A3 -E "^[A-Z]+[0-9]+ " "$OUT/ruff.log" | head -20
if [ ${#failed[@]} -gt 0 ]; then echo "== FAILED: ${failed[*]}"; exit 1; fi
echo "== All passed"
