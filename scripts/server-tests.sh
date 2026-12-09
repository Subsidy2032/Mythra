#!/usr/bin/env bash
# Runs the server's checks in a throwaway container: Ruff, Pyright and pytest, on the mounted server/ folder (the
# worker's image, with compose.dev.yaml's read-only mount), against the stack's Postgres. The dev tools are the ones
# server/pyproject.toml pins in its dev extra. At the end the container is stopped in the background, unless --keep.
#
#   scripts/server-tests.sh                          everything (about 3 minutes)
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
run pytest python -m pytest -p no:cacheprovider -q --deselect tests/test_static_checks.py "${pytest_args[@]}"

stop_later
if [ ${#failed[@]} -gt 0 ]; then
  echo "== FAILED: ${failed[*]}"
  exit 1
fi
echo "== All passed"
