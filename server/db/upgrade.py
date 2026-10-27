"""Brings the database up to date: runs the migrations, then syncs the catalog with the clients' models.

    python -m server.db.upgrade

compose.yaml's migrate service runs it before the API and workers start. Run it again after adding a migration or
changing a client's models.
"""

from alembic import command
from alembic.config import Config

from server.catalog_sync import sync_catalog
from server.config import Settings, get_settings
from server.db.engine import make_engine, make_session_factory
from server.logs import configure_logging
from server.paths import ALEMBIC_INI_FILE


def upgrade(settings: Settings) -> None:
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
