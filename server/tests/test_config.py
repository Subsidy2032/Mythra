import pydantic
import pytest

from server.config import Settings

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
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / ".env"
    path.write_text(ENV_FILE)
    return path


def test_values_come_from_the_env_file(env_file):
    settings = Settings(_env_file=env_file)

    url = settings.database_url()
    assert (url.host, url.port, url.username, url.password, url.database) == (
        "db.example", 6000, "user", "file-password", "main"
    )
    assert settings.test_database_url().database == "main_test"
    assert settings.anthropic_api_key.get_secret_value() == "secret-key"
    assert settings.openai_api_key is None


def test_environment_variables_override_the_file(env_file, monkeypatch):
    monkeypatch.setenv("MYTHRA_DB_PASSWORD", "env-password")
    assert Settings(_env_file=env_file).database_url().password == "env-password"


def test_missing_value_names_the_variable(env_file, monkeypatch):
    env_file.write_text(ENV_FILE.replace("MYTHRA_DB_HOST=db.example\n", ""))
    with pytest.raises(pydantic.ValidationError, match="mythra_db_host"):
        Settings(_env_file=env_file)


def test_secrets_are_hidden_when_printed(env_file):
    settings = Settings(_env_file=env_file)
    assert "secret-key" not in repr(settings)
    assert "file-password" not in repr(settings)
