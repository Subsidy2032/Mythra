# The server image, used by the api, worker and migrate services in compose.yaml.
# Build from the repo root (the package is imported as "server" from /app): docker build -f server/Dockerfile .
FROM python:3.12-slim

# PYTHONPATH makes "server" importable for every command, not only python -m (alembic needs it).
ENV PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MYTHRA_MEDIA_DIR=/data/media

WORKDIR /app

# Dependencies first, so changing the code doesn't reinstall them.
COPY server/pyproject.toml server/pyproject.toml
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('server/pyproject.toml', 'rb'))['project']['dependencies']))" \
        > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

# The media folder is created here, owned by the app user, so a new volume mounted on it is writable.
RUN useradd --create-home --uid 1000 mythra \
    && mkdir -p /data/media \
    && chown mythra:mythra /data/media

COPY server server

USER mythra
CMD ["uvicorn", "--factory", "server.api.app:app_from_settings", "--host", "0.0.0.0", "--port", "8000"]
