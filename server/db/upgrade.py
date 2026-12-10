"""Brings the database up to date: makes the secret key file on the first start, runs the migrations, then syncs the
catalog with the clients' models.

    python -m server.db.upgrade

compose.yaml's migrate service runs it before the API and workers start. Run it again after adding a migration or
changing a client's models.
"""

import logging

from alembic import command
from alembic.config import Config

from server.catalog_sync import sync_catalog
from server.config import Settings, get_settings
from server.db.engine import make_engine, make_session_factory
from server.deployment.secret import ensure_secret_key
from server.logs import configure_logging, log_event
from server.paths import ALEMBIC_INI_FILE

logger = logging.getLogger(__name__)


def upgrade(settings: Settings) -> None:
    if ensure_secret_key(settings.mythra_secret_key_file):
        log_event(
            logger, logging.WARNING, "secret key file created", path=str(settings.mythra_secret_key_file),
            note="back it up with the database; without it, providers' API keys have to be entered again",
        )
    config = Config(ALEMBIC_INI_FILE)
    config.attributes["url"] = settings.database_url()
    command.upgrade(config, "head")
    engine = make_engine(settings.database_url())
    try:
        sync_catalog(make_session_factory(engine))
    finally:
        engine.dispose()


def main() -> None:
    configure_logging()
    upgrade(get_settings())


if __name__ == "__main__":
    main()
