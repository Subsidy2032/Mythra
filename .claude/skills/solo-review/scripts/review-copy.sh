#!/usr/bin/env bash
# The copy to break: docker compose on the mounted code of the checked-out branch, as its own project, with its own
# ports, volumes and server image (without the optional extras, as a release's is), so nothing reaches the person's app.
#   review-copy.sh up -d --build | restart api worker | logs api | down -v
# API http://127.0.0.1:8010, client https://localhost:9753. MYTHRA_DEMO=true before it makes it a demo.
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$(cat "$HERE/root")" || exit 1
export MYTHRA_DB_PORT=5444 MYTHRA_API_PORT=8010 MYTHRA_CLIENT_PORT=9753 MYTHRA_SERVER_EXTRAS=
cloud=(); if [ -f "$HERE/cloud-build.yaml" ]; then cloud=(-f "$HERE/cloud-build.yaml"); fi
docker compose -p mythra-review -f compose.yaml -f compose.dev.yaml -f "$HERE/review-copy.yaml" "${cloud[@]}" "$@" || exit
# Told ready only once the API answers, so what comes next doesn't meet one that's still starting.
case "$1" in
  up | restart | start)
    for _ in $(seq 60); do
      curl -s -o /dev/null http://127.0.0.1:8010/docs && exit
      sleep 1
    done
    echo "The copy's API doesn't answer: see review-copy.sh logs api"
    exit 1
    ;;
esac
