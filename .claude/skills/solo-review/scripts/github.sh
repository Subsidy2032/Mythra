#!/usr/bin/env bash
# The pull request commands the solo skills need, by GitHub's REST API: a cloud session's proxy refuses GraphQL, which
# gh pr uses. They work the same on a person's own machine.
#   github.sh list                              the open pull requests from this repository's auto/ branches, oldest first
#   github.sh view <number>                     one, with whether it can be merged
#   github.sh create <base> <title> <body file> opens one from the checked-out branch, which has to be pushed
#   github.sh edit <number> <title> [body file]
#   github.sh comments <number>                 its comments, reviews and remarks on lines, each with who wrote it
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$(cat "$HERE/root" 2>/dev/null || git -C "$HERE" rev-parse --show-toplevel)"
. "$HERE/cloud-env.sh"
P='repos/{owner}/{repo}'
FIELDS='{number, title, head: .head.ref, sha: .head.sha, base: .base.ref, draft, state, merged_at, created_at, url: .html_url}'
command=${1:-}; shift || true
case "$command" in
  list)
    # Not from forks: the repository is public, and anyone can name a branch auto/something.
    gh api --paginate "$P/pulls?state=open&sort=created&direction=asc&per_page=100" \
      --jq ".[] | select((.head.ref | startswith(\"auto/\")) and .head.repo.full_name == .base.repo.full_name) | $FIELDS"
    ;;
  view)
    # GitHub works out mergeable after it's first asked for: null until then.
    for _ in $(seq 10); do
      said=$(gh api "$P/pulls/$1" --jq "$FIELDS + {mergeable, body}")
      if ! jq -e '.state == "open" and .mergeable == null' >/dev/null <<<"$said"; then break; fi
      sleep 3
    done
    echo "$said"
    ;;
  create)
    gh api -X POST "$P/pulls" -f head="$(git branch --show-current)" -f base="$1" -f title="$2" -F body=@"$3" --jq .html_url
    ;;
  edit)
    body=(); if [ -n "${3:-}" ]; then body=(-F body=@"$3"); fi
    gh api -X PATCH "$P/pulls/$1" -f title="$2" "${body[@]}" --jq .html_url
    ;;
  comments)
    WHO='user: .user.login, association: .author_association, body'
    gh api --paginate "$P/issues/$1/comments" --jq ".[] | {$WHO}"
    gh api --paginate "$P/pulls/$1/reviews" --jq ".[] | {$WHO, state}"
    gh api --paginate "$P/pulls/$1/comments" --jq ".[] | {$WHO, path, line}"
    ;;
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac
