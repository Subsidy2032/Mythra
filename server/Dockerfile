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
    MYTHRA_MEDIA_DIR=/data/media \
    MYTHRA_SECRET_KEY_FILE=/data/secret/secret.key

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

# The face models that find a shot's speaker for lip sync (server/production/speaker_faces.py, FACE_MODELS_DIR in
# server/paths.py): OpenCV's YuNet (MIT) and SFace (Apache 2.0), from opencv_zoo at a fixed commit, checked by hash.
ARG OPENCV_ZOO=https://media.githubusercontent.com/media/opencv/opencv_zoo/f12e12798e8314f7c074a6656816c048dcc95b7a/models
RUN python - "$OPENCV_ZOO" <<'EOF'
import hashlib
import pathlib
import sys
import urllib.request

folder = pathlib.Path("/opt/mythra/face-models")
folder.mkdir(parents=True, exist_ok=True)
files = {
    "face_detection_yunet/face_detection_yunet_2023mar.onnx":
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "face_recognition_sface/face_recognition_sface_2021dec.onnx":
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}
for path, digest in files.items():
    data = urllib.request.urlopen(f"{sys.argv[1]}/{path}", timeout=120).read()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit(f"{path} isn't the file expected (its SHA-256 differs)")
    (folder / pathlib.Path(path).name).write_bytes(data)
EOF

# The media, secret key and model weights folders are created here, owned by the app user, so new volumes mounted on
# them are writable; only the app user can read the secret key's.
RUN useradd --create-home --uid 1000 mythra \
    && mkdir -p /data/media /data/secret /data/huggingface \
    && chown mythra:mythra /data/media /data/secret /data/huggingface \
    && chmod 700 /data/secret

COPY server server

USER mythra
CMD ["uvicorn", "--factory", "server.api.app:app_from_settings", "--host", "0.0.0.0", "--port", "8000"]
