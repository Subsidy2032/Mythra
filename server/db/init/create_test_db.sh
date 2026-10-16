#!/bin/bash
# Runs once, when the database container is first created: adds the database the tests use.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
    -c "CREATE DATABASE \"$MYTHRA_TEST_DB_NAME\" OWNER \"$POSTGRES_USER\""
