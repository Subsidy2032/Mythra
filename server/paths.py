"""Central registry of filesystem paths used by the server.

Every path the server needs should be defined here and imported from here,
so moving a file or directory only requires changing this one place.
Only add paths that code actually reads; Python modules are reached by import.
"""

from pathlib import Path

# Root of the server package (the directory containing this file).
SERVER_DIR = Path(__file__).resolve().parent

# Directories
CLIENTS_DIR = SERVER_DIR / "clients"
MEDIA_DIR = SERVER_DIR / "data" / "media"
MIGRATIONS_DIR = SERVER_DIR / "db" / "migrations"
# Workflow files (server/production/workflow.py), one per workflow.
WORKFLOWS_DIR = SERVER_DIR / "workflows"

# Files
ENV_FILE = SERVER_DIR.parent / ".env"
ALEMBIC_INI_FILE = SERVER_DIR / "alembic.ini"
MODEL_LIMITS_FILE = SERVER_DIR / "model_limits.toml"
MODEL_PRICES_FILE = SERVER_DIR / "model_prices.toml"
# What a guest of a public demo may use (server/deployment/demo.py).
DEMO_FILE = SERVER_DIR / "demo.toml"
# The secret key providers' API keys are encrypted with (server/deployment/secret.py), made by the migrate step when
# running from the venv; Docker Compose keeps it in a volume of its own instead (MYTHRA_SECRET_KEY_FILE).
SECRET_KEY_FILE = SERVER_DIR / "data" / "secret.key"
# The face models that find a shot's speaker for lip sync (server/production/speaker_faces.py), downloaded into the
# server's image (server/Dockerfile), outside the server's code, which development mounts over.
FACE_MODELS_DIR = Path("/opt/mythra/face-models")
FACE_DETECTOR_FILE = FACE_MODELS_DIR / "face_detection_yunet_2023mar.onnx"
FACE_RECOGNIZER_FILE = FACE_MODELS_DIR / "face_recognition_sface_2021dec.onnx"

# Paths that may legitimately be missing: settings can come from real environment variables instead, and the secret key
# is made on the first start (somewhere else in Docker).
OPTIONAL_PATHS = {"ENV_FILE", "SECRET_KEY_FILE"}
