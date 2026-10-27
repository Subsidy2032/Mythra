"""Alembic environment: runs migrations against the database from the settings, or a connection passed in."""

from logging.config import fileConfig

from alembic import context

from server.config import get_settings
from server.db.engine import make_engine
from server.db.tables import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    # Keeps loggers set up before, such as the server's when server.db.upgrade runs the migrations.
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


# Tests pass their own connection or URL; otherwise use the database from .env.
connection = config.attributes.get("connection")
if connection is not None:
    run_migrations(connection)
else:
    engine = make_engine(config.attributes.get("url") or get_settings().database_url())
    with engine.connect() as connection:
        run_migrations(connection)
        connection.commit()
    engine.dispose()
