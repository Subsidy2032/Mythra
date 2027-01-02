#!/usr/bin/env bash
# The client's checks, all at the same time: Vitest, ESLint, the type check, and every end-to-end test, in shards that
# each have their own copy of the build, ports and fake API (the tests of one shard still run one by one).
#   client-checks.sh [shards]        6 shards, or 2 in a cloud session, which has 4 cores
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/cloud-env.sh"
if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then N=2; else N=6; fi; N=${1:-$N}; OUT=$(mktemp -d "$HERE/runs/client.XXXX"); C=$(cat "$HERE/root")/client
cd "$C" || exit 1
started=$(date +%s)
# The build and the type check both write .next's types, so the type check follows the build; the rest needn't wait.
npm test >"$OUT/test.log" 2>&1 & t=$!
npm run lint >"$OUT/lint.log" 2>&1 & l=$!
failed=()
npm run build >"$OUT/build.log" 2>&1 || { tail -30 "$OUT/build.log"; failed+=(build); }
npm run typecheck >"$OUT/typecheck.log" 2>&1 & c=$!
pids=()
if [ ${#failed[@]} -eq 0 ]; then
  # The fake API reads the staged scene that the server's tests have, by its place beside client/: runs/e2e/ here, where
  # the shards are.
  mkdir -p "$HERE/runs/e2e/server/tests" && cp "$C/../server/tests/stage_scene.json" "$HERE/runs/e2e/server/tests/"
  for i in $(seq "$N"); do
    d="$HERE/runs/e2e/$i"; mkdir -p "$d"
    rsync -a --delete --exclude node_modules --exclude .next --exclude test-results --exclude playwright-report "$C/" "$d/"
    ln -sfn "$C/node_modules" "$d/node_modules"
    rm -rf "$d/.next"; mkdir -p "$d/.next"
    cp -r "$C/.next/standalone" "$d/.next/standalone"; cp -r "$C/.next/static" "$d/.next/standalone/.next/"
    sed -i "s/APP_PORT = 3100/APP_PORT = $((3100+i))/; s/API_PORT = 4010/API_PORT = $((4010+i))/" "$d/e2e/servers.ts"
    sed -i 's#npm run build && cp -r .next/static .next/standalone/.next/ && ##' "$d/playwright.config.ts"
    # A cloud session can't download Playwright's own browser, but has a Chrome.
    if [ "${CLAUDE_CODE_REMOTE:-}" = true ] && [ -n "${CHROME_PATH:-}" ]; then
      sed -i "s#trace: \"retain-on-failure\",#&\n    launchOptions: { executablePath: \"$CHROME_PATH\" },#" "$d/playwright.config.ts"
      grep -q executablePath "$d/playwright.config.ts" ||
        { echo "playwright.config.ts has changed: update client-checks.sh"; failed+=(e2e-setup); break; }
    fi
    # The shards would share a server without these, if the files they change are ever written otherwise.
    grep -q "APP_PORT = $((3100+i))" "$d/e2e/servers.ts" && grep -q "API_PORT = $((4010+i))" "$d/e2e/servers.ts" &&
      ! grep -q "npm run build" "$d/playwright.config.ts" ||
      { echo "e2e/servers.ts or playwright.config.ts has changed: update client-checks.sh"; failed+=(e2e-setup); break; }
    (cd "$d" && CI=1 npx playwright test --fully-parallel --workers=1 --shard="$i/$N") >"$OUT/e2e$i.log" 2>&1 & pids+=($!)
  done
fi
wait $t || failed+=(test); wait $l || failed+=(lint); wait $c || failed+=(typecheck)
for k in "${!pids[@]}"; do wait "${pids[$k]}" || failed+=("e2e$((k+1))"); done
grep -E "Tests  " "$OUT/test.log"
echo "e2e passed in all: $(cat "$OUT"/e2e*.log | grep -oE '^ +[0-9]+ passed' | awk '{s+=$1} END {print s}') of $(cd "$C" && npx playwright test --list 2>/dev/null | grep -oE 'Total: [0-9]+' )"
echo "in $(($(date +%s)-started))s, logs in $OUT"
if [ ${#failed[@]} -gt 0 ]; then
  # What went wrong, so its logs needn't be searched for it.
  grep -hE "^ +(FAIL|×|✘)|error TS|Error:|^ +Expected|^ +Received" "$OUT"/*.log | sort -u | cut -c1-300 | head -40
  echo "== FAILED: ${failed[*]}"
  exit 1
fi
echo "== All passed"
