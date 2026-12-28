#!/usr/bin/env bash
# Gets a Claude Code cloud session's machine ready for the solo skills: Docker, a .env with the example's values, the
# server's image, the review's copy of Mythra (whose Postgres the tests use) and the client's packages. Safe to run
# again: after the machine was replaced, and when a branch changes the images or the packages.
#   cloud-setup.sh          from the folder setup.sh made
# It never runs on a person's own machine, where the app and its data are theirs.
set -uo pipefail
if [ "${CLAUDE_CODE_REMOTE:-}" != true ]; then echo "Not a cloud session: nothing done"; exit 1; fi
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$(cat "$HERE/root")" || exit 1
. "$HERE/cloud-env.sh"
LOG=$HERE/runs/cloud-setup.log; mkdir -p "$HERE/runs"; : > "$LOG"
step() {
  echo "== $1"; shift
  if ! "$@" >>"$LOG" 2>&1; then tail -25 "$LOG"; echo "== FAILED (all of it in $LOG)"; exit 1; fi
}
docker_up() {
  docker info >/dev/null 2>&1 && return
  service docker start || (nohup dockerd >"$HERE/runs/dockerd.log" 2>&1 &)
  for _ in $(seq 30); do docker info >/dev/null 2>&1 && return; sleep 1; done
  return 1
}
settings() {
  [ -f .env ] || { cp .env.example .env && echo 'COMPOSE_FILE=compose.yaml:compose.dev.yaml' >> .env; }
}
packages() {
  local now; now=$(sha256sum client/package-lock.json)
  [ "$(cat "$HERE/runs/packages" 2>/dev/null)" = "$now" ] && [ -d client/node_modules ] && return
  (cd client && npm ci) && echo "$now" > "$HERE/runs/packages"
}
step "Docker" docker_up
step "Settings" settings
step "Server image" docker compose build migrate
step "The copy" "$HERE/review-copy.sh" up -d --build
step "Client packages" packages
echo "Node $(node --version), browser: ${CHROME_PATH:-none}, repository: $GH_REPO"
echo "== Ready"
