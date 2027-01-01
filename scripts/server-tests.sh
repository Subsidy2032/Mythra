#!/usr/bin/env bash
# Runs the server's checks in a throwaway container: Ruff, Pyright and pytest, on the mounted server/ folder (the
# worker's image, with compose.dev.yaml's read-only mount), against the stack's Postgres. The dev tools are the ones
# server/pyproject.toml pins in its dev extra. At the end the container is stopped in the background, unless --keep.
#
# A run of every test is split into parts that run at the same time, one for each of the machine's cores (at most 8),
# each with a database of its own. MYTHRA_TEST_PARTS=1 runs them one after another, as they're listed.
#
#   scripts/server-tests.sh                          everything
#   scripts/server-tests.sh tests/test_errors.py     Ruff, Pyright and these tests (pytest's arguments, from server/)
#   scripts/server-tests.sh --keep -k timeline       keep the container for the next run, which then starts at once
#   scripts/server-tests.sh --no-checks tests/...    pytest only, without Ruff and Pyright
#   scripts/server-tests.sh --stop                   only stop a kept container
#
# Exits nonzero when any check fails. tests/test_static_checks.py is left out: it runs Ruff and Pyright from the
# repo's .venv, and this runs them itself.

set -uo pipefail
cd "$(dirname "$0")/.."

NAME=mythra-tests
# compose.dev.yaml for its mount of server/, without .env's COMPOSE_FILE: the tests need no GPU. This builds nothing,
# and the image it runs has whatever extras MYTHRA_SERVER_EXTRAS gave it.
COMPOSE=(docker compose -f compose.yaml -f compose.dev.yaml)

keep=false
checks=true
pytest_args=()
for arg in "$@"; do
  case "$arg" in
    --keep) keep=true ;;
    --no-checks) checks=false ;;
    --stop)
      docker stop -t 1 "$NAME" >/dev/null 2>&1 && echo "Stopped $NAME" || echo "$NAME isn't running"
      exit 0
      ;;
    *) pytest_args+=("$arg") ;;
  esac
done

# Stopped in the background: docker stop waits for the container to exit, and the script needn't.
stop_later() {
  if [ "$keep" = false ]; then
    # Renamed first, at once, so a run started meanwhile makes a new one rather than using one that's stopping.
    local stopping="$NAME-stopping-$$"
    docker rename "$NAME" "$stopping" 2>/dev/null || stopping=$NAME
    nohup docker stop -t 1 "$stopping" >/dev/null 2>&1 &
    disown
    echo "== Stopping $NAME in the background"
  else
    echo "== Kept $NAME for the next run (scripts/server-tests.sh --stop stops it)"
  fi
}

if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  echo "== Starting $NAME"
  # The tests make their own database in the stack's Postgres (see tests/conftest.py). Compose's progress is only
  # shown when it fails.
  if ! said=$("${COMPOSE[@]}" up -d --wait postgres 2>&1); then
    echo "$said"
    echo "Postgres didn't start"
    exit 1
  fi
  if ! said=$("${COMPOSE[@]}" run -d --rm --no-deps --name "$NAME" worker sleep infinity 2>&1); then
    echo "$said"
    echo "$NAME didn't start"
    exit 1
  fi
fi

if ! docker exec "$NAME" test -f /tmp/dev-tools-installed; then
  echo "== Installing the dev tools"
  # Pyright's bundled Node needs libatomic, which the slim image lacks.
  docker exec -u root -e DEBIAN_FRONTEND=noninteractive "$NAME" sh -c \
    'ldconfig -p | grep -q libatomic.so.1 || (apt-get update -qq && apt-get install -y -qq libatomic1) >/dev/null 2>&1'
  docker exec "$NAME" sh -c '
    python -c "import tomllib; print(\"\\n\".join(tomllib.load(open(\"/app/server/pyproject.toml\", \"rb\"))[\"project\"][\"optional-dependencies\"][\"dev\"]))" |
      xargs pip install -q --disable-pip-version-check --no-warn-script-location' &&
    docker exec "$NAME" touch /tmp/dev-tools-installed ||
    { echo "Installing the dev tools failed"; stop_later; exit 1; }
fi

failed=()
run() {
  local label=$1
  shift
  echo "== $label"
  # The server folder is mounted read-only, so no tool writes a cache into it.
  docker exec -w /app/server "$NAME" "$@" || failed+=("$label")
}

if [ "$checks" = true ]; then
  run Ruff python -m ruff check --no-cache .
  # Its settings name the repo's .venv, which the container hasn't: it uses the container's Python instead, and
  # says so on every run.
  run Pyright bash -c 'set -o pipefail; python -m pyright 2>&1 | { grep -v "subdirectory not found in venv path" || true; }'
fi
pytest=(python -m pytest -p no:cacheprovider -q --deselect tests/test_static_checks.py)

psql_all() {
  # Without a notice for each database that isn't there to drop.
  "${COMPOSE[@]}" exec -T -e PGOPTIONS=--client-min-messages=warning postgres sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres' 2>&1
}

# Every test, in this many parts at once. Each part's output is shown whole when something in it fails.
in_parts() {
  local parts=$1 part status=0 pids=() databases="" logs
  logs=$(mktemp -d)
  # Dealt out one by one, so the slow ones of a file are spread over the parts.
  if ! docker exec -w /app/server "$NAME" sh -c '"$@" --collect-only >/tmp/collected 2>&1 &&
      rm -f /tmp/part.* && grep :: /tmp/collected | awk -v parts='"$parts"' "{ print > (\"/tmp/part.\" (NR % parts + 1)) }" ||
      { tail -40 /tmp/collected; exit 1; }' sh "${pytest[@]}"; then
    echo "The tests couldn't be collected"
    return 1
  fi
  for part in $(seq "$parts"); do
    databases+="DROP DATABASE IF EXISTS mythra_test_part_$part; "
  done
  if ! { echo "$databases"; for part in $(seq "$parts"); do echo "CREATE DATABASE mythra_test_part_$part;"; done; } | psql_all; then
    echo "The parts' databases couldn't be made"
    return 1
  fi
  for part in $(seq "$parts"); do
    docker exec -w /app/server -e MYTHRA_TEST_DB_NAME="mythra_test_part_$part" "$NAME" "${pytest[@]}" "@/tmp/part.$part" \
      >"$logs/$part" 2>&1 &
    pids+=($!)
  done
  for part in $(seq "$parts"); do
    if wait "${pids[part - 1]}"; then
      echo "Part $part of $parts: $(tail -1 "$logs/$part")"
    else
      status=1
      echo "Part $part of $parts:"
      cat "$logs/$part"
    fi
  done
  echo "Collected $(docker exec "$NAME" grep -c :: /tmp/collected), passed $(cat "$logs"/* | grep -oE '[0-9]+ passed' | awk '{ all += $1 } END { print all + 0 }')"
  echo "$databases" | psql_all
  rm -r "$logs"
  return $status
}

cores=$(docker exec "$NAME" nproc)
parts=${MYTHRA_TEST_PARTS:-$((cores < 8 ? cores : 8))}
if [ ${#pytest_args[@]} -eq 0 ] && [ "$parts" -gt 1 ]; then
  echo "== pytest, in $parts parts"
  in_parts "$parts" || failed+=(pytest)
else
  run pytest "${pytest[@]}" "${pytest_args[@]}"
fi

stop_later
if [ ${#failed[@]} -gt 0 ]; then
  echo "== FAILED: ${failed[*]}"
  exit 1
fi
echo "== All passed"
