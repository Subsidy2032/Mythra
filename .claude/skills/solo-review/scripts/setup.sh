#!/usr/bin/env bash
# Copies these scripts out of the checkout, whose branch changes during the run (an auto/ branch may have older ones, or
# none), and notes the repository they work on. Run it from the starting branch:
#   .claude/skills/solo-review/scripts/setup.sh <a folder in the scratchpad>
# The scripts there keep their logs and temporary copies beside them, in runs/.
set -euo pipefail
FROM=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1/runs"
TO=$(cd "$1" && pwd)
cp "$FROM"/* "$TO/"
git -C "$FROM" rev-parse --show-toplevel > "$TO/root"
echo "Scripts for $(cat "$TO/root") in $TO"
