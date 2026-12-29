# What a Claude Code cloud session needs in its commands; sourced by the scripts here, and before npm or gh commands
# run by hand (. $R/cloud-env.sh). On a person's own machine it changes nothing.
if [ "${CLAUDE_CODE_REMOTE:-}" = true ]; then
  # As in client/Dockerfile; the machine's default Node is older.
  if [ -d /opt/node24/bin ]; then PATH=/opt/node24/bin:$PATH; fi
  export PATH NEXT_TELEMETRY_DISABLED=1
  # The repository for gh, which may not recognise a remote that goes through the session's GitHub proxy.
  if [ -z "${GH_REPO:-}" ]; then
    GH_REPO=$(git -C "$(cat "$(dirname "${BASH_SOURCE[0]}")/root" 2>/dev/null || echo .)" remote get-url origin |
      sed -E 's#/+$##; s#\.git$##; s#^.*[:/]([^/:]+/[^/]+)$#\1#')
    export GH_REPO
  fi
fi
