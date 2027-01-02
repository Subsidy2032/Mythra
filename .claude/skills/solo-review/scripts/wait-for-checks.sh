#!/usr/bin/env bash
# Waits until GitHub's server and client checks have ended on a commit (about 12 minutes): 0 when both succeeded.
#   wait-for-checks.sh <the pushed sha> [minutes]      40 minutes unless told: a job is stopped at 30
# Exits with 2 when they haven't ended by then, to be run again.
HERE=$(cd "$(dirname "$0")" && pwd); cd "$(cat "$HERE/root")" || exit 1
. "$HERE/cloud-env.sh"
for _ in $(seq $((${2:-40} * 3))); do
  said=$(gh api "repos/{owner}/{repo}/commits/$1/check-runs" \
    --jq '.check_runs[] | select(.name == "server" or .name == "client") | "\(.name) \(.conclusion // "running")"')
  if [ "$(grep -cE '^(server|client) ' <<<"$said")" -ge 2 ] && ! grep -q running <<<"$said"; then
    echo "$said"
    grep -q cancelled <<<"$said" && echo "Cancelled: a newer push replaced it, so wait on that commit instead"
    [ "$(grep -c ' success$' <<<"$said")" -eq "$(wc -l <<<"$said")" ]
    exit
  fi
  sleep 20
done
echo "Not ended: ${said:-no checks listed}"
exit 2
