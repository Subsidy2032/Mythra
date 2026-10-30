import pydantic
import pytest

from server.config import Settings, env_secret, get_settings
from server.paths import MEDIA_DIR
from server.production.store import ProjectStore

ENV_FILE = """
MYTHRA_DB_HOST=db.example
MYTHRA_DB_PORT=6000
MYTHRA_DB_USER=user
MYTHRA_DB_PASSWORD=file-password
MYTHRA_DB_NAME=main
MYTHRA_TEST_DB_NAME=main_test
ANTHROPIC_API_KEY=secret-key
"""


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    # Real variables from the developer's shell would override the file, so clear them.
    for name in ("HOST", "PORT", "USER", "PASSWORD", "NAME"):
        monkeypatch.delenv(f"MYTHRA_DB_{name}", raising=False)
    monkeypatch.delenv("MYTHRA_TEST_DB_NAME", raising=False)
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "EMPTY_API_KEY", "NEW_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".env"
    path.write_text(ENV_FILE)
    return path


def test_values_come_from_the_env_file(env_file):
    settings = Settings.load(env_file)

    url = settings.database_url()
    assert (url.host, url.port, url.username, url.password, url.database) == (
        "db.example", 6000, "user", "file-password", "main"
    )
    assert settings.test_database_url().database == "main_test"


def test_environment_variables_override_the_file(env_file, monkeypatch):
    monkeypatch.setenv("MYTHRA_DB_PASSWORD", "env-password")
    assert Settings.load(env_file).database_url().password == "env-password"


def test_secrets_are_read_by_name_from_the_env_file(env_file):
    assert env_secret("ANTHROPIC_API_KEY", env_file) == "secret-key"
    assert env_secret("OPENAI_API_KEY", env_file) is None


def test_secrets_in_the_environment_override_the_file(env_file, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    assert env_secret("ANTHROPIC_API_KEY", env_file) == "env-key"


def test_empty_or_missing_secrets_are_none(env_file, monkeypatch, tmp_path):
    env_file.write_text(ENV_FILE + "EMPTY_API_KEY=\n")
    assert env_secret("EMPTY_API_KEY", env_file) is None
    assert env_secret("ANTHROPIC_API_KEY", tmp_path / "missing.env") is None


def test_a_secret_added_to_the_file_is_read_at_once(env_file):
    assert env_secret("NEW_API_KEY", env_file) is None
    env_file.write_text(ENV_FILE + "NEW_API_KEY=new-key\n")
    assert env_secret("NEW_API_KEY", env_file) == "new-key"


def test_missing_value_names_the_variable(env_file, monkeypatch):
    env_file.write_text(ENV_FILE.replace("MYTHRA_DB_HOST=db.example\n", ""))
    with pytest.raises(pydantic.ValidationError, match="mythra_db_host"):
        Settings.load(env_file)


def test_secrets_are_hidden_when_printed(env_file):
    settings = Settings.load(env_file)
    assert "secret-key" not in repr(settings)
    assert "file-password" not in repr(settings)


def test_media_folder_defaults_to_the_server_data_folder(env_file, monkeypatch):
    monkeypatch.delenv("MYTHRA_MEDIA_DIR", raising=False)
    assert Settings.load(env_file).mythra_media_dir == MEDIA_DIR


def test_store_uses_the_media_folder_from_the_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("MYTHRA_MEDIA_DIR", str(tmp_path / "media"))
    get_settings.cache_clear()
    try:
        assert ProjectStore.from_settings().media.root == tmp_path / "media"
    finally:
        get_settings.cache_clear()


def test_log_settings_come_from_the_env_file(env_file, monkeypatch):
    monkeypatch.delenv("MYTHRA_LOG_LEVEL", raising=False)
    monkeypatch.delenv("MYTHRA_LOG_FORMAT", raising=False)
    env_file.write_text(ENV_FILE + "MYTHRA_LOG_LEVEL=DEBUG\nMYTHRA_LOG_FORMAT=json\n")
    settings = Settings.load(env_file)
    assert (settings.mythra_log_level, settings.mythra_log_format) == ("DEBUG", "json")


@pytest.mark.parametrize("line", ["MYTHRA_LOG_LEVEL=LOUD", "MYTHRA_LOG_FORMAT=xml"])
def test_invalid_log_settings_are_rejected(env_file, monkeypatch, line):
    monkeypatch.delenv("MYTHRA_LOG_LEVEL", raising=False)
    monkeypatch.delenv("MYTHRA_LOG_FORMAT", raising=False)
    env_file.write_text(ENV_FILE + line + "\n")
    with pytest.raises(pydantic.ValidationError):
        Settings.load(env_file)


def test_worker_poll_interval_must_be_positive(env_file, monkeypatch):
    monkeypatch.delenv("MYTHRA_WORKER_POLL_SECONDS", raising=False)
    assert Settings.load(env_file).mythra_worker_poll_seconds == 1.0

    monkeypatch.setenv("MYTHRA_WORKER_POLL_SECONDS", "0")
    with pytest.raises(pydantic.ValidationError, match="mythra_worker_poll_seconds"):
        Settings.load(env_file)


def test_model_limits_are_read_as_json(env_file, monkeypatch):
    monkeypatch.setenv("MYTHRA_MODEL_LIMITS", '{"sync": 3, "openai-images": {"at_once": 5, "per_minute": 50}}')
    assert Settings.load(env_file).mythra_model_limits == {"sync": 3, "openai-images": {"at_once": 5, "per_minute": 50}}


def test_model_limits_must_be_positive(env_file, monkeypatch):
    monkeypatch.setenv("MYTHRA_MODEL_LIMITS", '{"sync": 0}')
    with pytest.raises(pydantic.ValidationError, match=r"mythra_model_limits\.sync"):
        Settings.load(env_file)
