# The server image, used by the api, worker and migrate services in compose.yaml.
# Build from the repo root (the package is imported as "server" from /app): docker build -f server/Dockerfile .

# The libraries clients need, from the requirements.txt each client package may have, in one file. This stage
# reruns whenever a client changes, but an unchanged file keeps the install below cached.
FROM python:3.12-slim AS client-requirements
COPY server/clients /clients
RUN find /clients -name requirements.txt | sort | xargs -r cat > /client-requirements.txt

FROM python:3.12-slim

# PYTHONPATH makes "server" importable for every command, not only python -m (alembic needs it).
ENV PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MYTHRA_MEDIA_DIR=/data/media

WORKDIR /app

# Optional extras from pyproject.toml to install too, comma-separated: "local" for models on the GPU (set by
# compose.gpu.yaml). torch comes from the PyTorch CUDA index.
ARG MYTHRA_SERVER_EXTRAS=""

# Dependencies first, so changing the code doesn't reinstall them.
COPY server/pyproject.toml server/pyproject.toml
COPY --from=client-requirements /client-requirements.txt /tmp/client-requirements.txt
RUN python -c "import sys, tomllib; project = tomllib.load(open('server/pyproject.toml', 'rb'))['project']; \
extras = [name for name in sys.argv[1].split(',') if name]; \
print('\n'.join(project['dependencies'] + [d for name in extras for d in project['optional-dependencies'][name]]))" \
        "$MYTHRA_SERVER_EXTRAS" > /tmp/requirements.txt \
    && pip install --extra-index-url https://download.pytorch.org/whl/cu130 \
        -r /tmp/requirements.txt -r /tmp/client-requirements.txt \
    && rm /tmp/requirements.txt /tmp/client-requirements.txt

# The media and model weights folders are created here, owned by the app user, so new volumes mounted on them
# are writable.
RUN useradd --create-home --uid 1000 mythra \
    && mkdir -p /data/media /data/huggingface \
    && chown mythra:mythra /data/media /data/huggingface

COPY server server

USER mythra
CMD ["uvicorn", "--factory", "server.api.app:app_from_settings", "--host", "0.0.0.0", "--port", "8000"]
