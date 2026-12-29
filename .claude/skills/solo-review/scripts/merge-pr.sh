#!/usr/bin/env bash
# Merges one of the stack's pull requests after checking every condition, moves those built on it, deletes its branch.
#   merge-pr.sh <number> <reviewed sha>            merges it
#   merge-pr.sh --check <number> <reviewed sha>    only says whether it could
# In a cloud session it merges by the REST API, since the session's proxy refuses gh pr, and keeps the branch, since the
# proxy refuses to delete one.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); cd "$(cat "$HERE/root")"
. "$HERE/cloud-env.sh"
cloud=false; if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then cloud=true; fi
only_check=false; if [ "$1" = --check ]; then only_check=true; shift; fi
N=$1; H=$(git rev-parse --verify "$2^{commit}")
git fetch -q origin
read -r head base mergeable draft branch < <("$HERE/github.sh" view "$N" | jq -r '"\(.sha) \(.base) \(.mergeable) \(.draft) \(.head)"')
stop() { echo "NOT MERGED: $1"; exit 1; }
[[ $branch == auto/* ]] || stop "not an auto/ branch: $branch"
[[ $base != auto/* ]] || stop "it's built on $base, which has to be merged first"
[ "$head" = "$H" ] || stop "its head is $head"
[ "$draft" = false ] || stop "a draft"
[ "$mergeable" = true ] || stop "GitHub says mergeable is $mergeable"
[ "$(git merge-tree --write-tree "$H" "origin/$base")" = "$(git rev-parse "$H^{tree}")" ] || stop "its base has something new"
checks=$(gh api "repos/{owner}/{repo}/commits/$H/check-runs" --jq '[.check_runs[]|select(.name=="server" or .name=="client")]|"\(length) \(all(.conclusion=="success"))"')
[[ $checks =~ ^[2-9]\ true$ ]] || stop "checks: $checks"
if $only_check; then echo "#$N can be merged into $base"; exit 0; fi
# main asks for an approval that its only maintainer can't give their own pull request. --admin skips the checks too,
# so it comes only after those above.
if $cloud; then
  # The REST API passes main's rule by itself for someone who may; when it refuses, that's the end of it.
  gh api -X PUT "repos/{owner}/{repo}/pulls/$N/merge" -f merge_method=merge -f sha="$H" --jq .message || stop "GitHub refused it"
else
  admin=(); if [ "$base" = main ]; then admin=(--admin); fi
  gh pr merge "$N" --merge --match-head-commit "$H" "${admin[@]}"
fi
[ -n "$("$HERE/github.sh" view "$N" | jq -r '.merged_at // empty')" ] || stop "GitHub doesn't say it's merged"
built_on() { gh api --paginate "repos/{owner}/{repo}/pulls?state=open&per_page=100" --jq ".[] | select(.base.ref == \"$branch\") | .number"; }
for n in $(built_on); do
  gh api -X PATCH "repos/{owner}/{repo}/pulls/$n" -f base="$base" --jq '"#\(.number) now on \(.base.ref), \(.state)"'
done
[ -z "$(built_on)" ] || { echo "Merged, but its branch still has pull requests on it: kept"; exit 1; }
if $cloud; then echo "Kept its branch, $branch"; else git push --force-with-lease="$branch:$H" origin ":$branch" 2>&1 | tail -1; fi
git fetch -q --prune origin
echo "#$N merged into $base as $(gh api "repos/{owner}/{repo}/pulls/$N" --jq .merge_commit_sha)"
"$HERE/github.sh" list | jq -r '"  #\(.number) on \(.base)"'
