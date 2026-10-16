from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import func, inspect, select

from server.catalog import DEFAULT_PLATFORM
from server.db.tables import Base, ModelRow


def test_migrations_match_the_table_definitions(db_engine):
    with db_engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == [], "server/db/tables.py changed without a migration; generate one with alembic"


def test_migrations_downgrade_and_upgrade_cleanly(db_engine):
    # One transaction, so a failure leaves the test database as it was.
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "base")
        assert set(inspect(connection).get_table_names()) == {"alembic_version"}

        command.upgrade(config, "head")
        assert set(Base.metadata.tables) <= set(inspect(connection).get_table_names())
        # The catalog is seeded again, including the default platform new projects use.
        default_models = select(func.count()).select_from(ModelRow).where(ModelRow.platform == DEFAULT_PLATFORM)
        assert connection.scalar(default_models) > 0
        transaction.rollback()
