"""Settings read from the environment and the repo's .env file (see .env.example).

Real environment variables override values in .env.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from server.paths import ENV_FILE, MEDIA_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    mythra_db_host: str
    mythra_db_port: int
    mythra_db_user: str
    mythra_db_password: SecretStr
    mythra_db_name: str
    mythra_test_db_name: str

    # Where generated media files are stored; set it to a mounted volume on a server.
    mythra_media_dir: Path = MEDIA_DIR

    # How long a worker waits before checking again when no job is queued.
    mythra_worker_poll_seconds: PositiveFloat = 1.0
    # How many generations a worker runs at once, across its jobs; models' own limits apply on top.
    mythra_worker_threads: PositiveInt = 8
    # Limits of groups of models or of models ("platform/id") over server/model_limits.toml's, for this deployment's
    # accounts: a number for how many run at once, or any of at_once, per_minute and per_day, such as
    # {"sync": 3, "openai-images": {"per_minute": 50}}.
    mythra_model_limits: dict[str, PositiveInt | dict[str, PositiveInt]] = {}
    # Prices of platforms or models ("platform/id") over server/model_prices.toml's, for this deployment's plans: a
    # platform's billing and plan, or a model's rates, such as
    # {"elevenlabs": {"plan_price": 99}, "sync/sync-3": {"frames": 0.00508}}.
    mythra_model_prices: dict[str, dict[str, Any]] = {}

    mythra_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # "text" for reading in a terminal, "json" (one object per line) for a log collector.
    mythra_log_format: Literal["text", "json"] = "text"

    # Where the Ollama service that runs local text models listens (see docs/local-models.md).
    mythra_ollama_url: str = "http://127.0.0.1:11434"

    # Providers' API keys aren't settings: each platform's clients name the variable they read (env_secret).

    @classmethod
    def load(cls, env_file: Path | None = ENV_FILE, **values: Any) -> "Settings":
        """Settings from the environment and env_file (None for none), with values taking precedence over both."""
        # Pyright reads the required fields as required arguments; pydantic-settings fills them from the environment.
        return cls(_env_file=env_file, **values)  # pyright: ignore[reportCallIssue]

    def database_url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.mythra_db_user,
            password=self.mythra_db_password.get_secret_value(),
            host=self.mythra_db_host,
            port=self.mythra_db_port,
            database=database or self.mythra_db_name,
        )

    def test_database_url(self) -> URL:
        return self.database_url(self.mythra_test_db_name)


@lru_cache
def get_settings() -> Settings:
    return Settings.load()


def env_secret(name: str, env_file: Path | None = None) -> str | None:
    """A secret by its variable's name, such as a provider's API key: from the environment, else from env_file (the
    repo's .env by default), read each time so a key added there is used without a restart. None when it's unset or
    empty."""
    value = os.environ.get(name)
    env_file = env_file or ENV_FILE
    if not value and env_file.is_file():
        value = dotenv_values(env_file).get(name)
    return value or None
