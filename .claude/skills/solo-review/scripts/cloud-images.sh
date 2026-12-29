#!/usr/bin/env bash
# In a cloud session, image builds don't get the machine's proxy or trust its certificates. This makes the base images
# trust them, and writes cloud-build.yaml, which gives the builds (never the running containers) the proxy.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); D=$HERE/runs/base; mkdir -p "$D"
cp /root/.ccr/ca-bundle.crt "$D/ca-bundle.crt"
cat > "$D/python" <<'D'
FROM docker.io/library/python:3.12-slim
COPY ca-bundle.crt /tmp/ca-bundle.crt
RUN cat /tmp/ca-bundle.crt >> /etc/ssl/certs/ca-certificates.crt && rm /tmp/ca-bundle.crt \
 && printf '[global]\nretries = 1\n' > /etc/pip.conf \
 && find /etc/apt -name '*.sources' -o -name 'sources.list' | xargs -r sed -i 's#http://deb.debian.org#https://deb.debian.org#g'
D
cat > "$D/node" <<'D'
FROM docker.io/library/node:24-slim
COPY ca-bundle.crt /etc/ssl/certs/session-ca.crt
ENV NODE_EXTRA_CA_CERTS=/etc/ssl/certs/session-ca.crt
D
for pair in python:3.12-slim node:24-slim; do
  # Only once: the new image takes the name of the one it's made from.
  [ "$(docker image inspect -f '{{index .Config.Labels "session-ca"}}' "$pair" 2>/dev/null)" = yes ] ||
    docker build --label session-ca=yes -t "$pair" -f "$D/${pair%%:*}" "$D" &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done
build() { printf '    build:\n      network: host\n      args:\n        HTTPS_PROXY: "%s"\n        https_proxy: "%s"\n        NO_PROXY: "%s"\n        no_proxy: "%s"\n' "$HTTPS_PROXY" "$HTTPS_PROXY" "$NO_PROXY" "$NO_PROXY"; }
{ echo "services:"; echo "  migrate:"; build; echo "  client:"; build
  # The checkout is root's here, and the dev server writes next-env.d.ts in it.
  echo '    user: "0:0"'; } > "$HERE/cloud-build.yaml"
