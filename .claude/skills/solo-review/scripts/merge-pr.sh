#!/usr/bin/env bash
# Merges one of the stack's pull requests after checking every condition, moves those built on it, deletes its branch.
#   merge-pr.sh <number> <reviewed sha>            merges it
#   merge-pr.sh --check <number> <reviewed sha>    only says whether it could
set -euo pipefail
cd "$(cat "$(dirname "$0")/root")"
only_check=false; if [ "$1" = --check ]; then only_check=true; shift; fi
N=$1; H=$(git rev-parse --verify "$2^{commit}")
git fetch -q origin
read -r head base mergeable draft branch < <(gh pr view "$N" --json headRefOid,baseRefName,mergeable,isDraft,headRefName --jq '"\(.headRefOid) \(.baseRefName) \(.mergeable) \(.isDraft) \(.headRefName)"')
stop() { echo "NOT MERGED: $1"; exit 1; }
[[ $branch == auto/* ]] || stop "not an auto/ branch: $branch"
[[ $base != auto/* ]] || stop "it's built on $base, which has to be merged first"
[ "$head" = "$H" ] || stop "its head is $head"
[ "$draft" = false ] || stop "a draft"
[ "$mergeable" = MERGEABLE ] || stop "$mergeable"
[ "$(git merge-tree --write-tree "$H" "origin/$base")" = "$(git rev-parse "$H^{tree}")" ] || stop "its base has something new"
checks=$(gh api "repos/{owner}/{repo}/commits/$H/check-runs" --jq '[.check_runs[]|select(.name=="server" or .name=="client")]|"\(length) \(all(.conclusion=="success"))"')
[[ $checks =~ ^[2-9]\ true$ ]] || stop "checks: $checks"
if $only_check; then echo "#$N can be merged into $base"; exit 0; fi
# main asks for an approval that its only maintainer can't give their own pull request. --admin skips the checks too,
# so it comes only after those above.
admin=(); if [ "$base" = main ]; then admin=(--admin); fi
gh pr merge "$N" --merge --match-head-commit "$H" "${admin[@]}"
[ "$(gh pr view "$N" --json state --jq .state)" = MERGED ] || stop "GitHub doesn't say it's merged"
for n in $(gh pr list --state open --base "$branch" --json number --jq '.[].number'); do
  gh api -X PATCH "repos/{owner}/{repo}/pulls/$n" -f base="$base" --jq '"#\(.number) now on \(.base.ref), \(.state)"'
done
[ -z "$(gh pr list --state open --base "$branch" --json number --jq '.[].number')" ] || { echo "Merged, but its branch still has pull requests on it: kept"; exit 1; }
git push --force-with-lease="$branch:$H" origin ":$branch" 2>&1 | tail -1
git fetch -q --prune origin
echo "#$N merged into $base as $(gh pr view "$N" --json mergeCommit --jq .mergeCommit.oid)"
gh pr list --state open --json number,baseRefName --jq '.[]|"  #\(.number) on \(.baseRefName)"'
