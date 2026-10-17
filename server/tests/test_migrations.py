import json

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import inspect, select, text

from server.constants.ai_platforms import ModelType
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
        # The catalog is seeded again, with a default model for every type.
        default_types = set(connection.scalars(select(ModelRow.type).where(ModelRow.is_default)))
        assert default_types == {model_type.value for model_type in ModelType}
        transaction.rollback()


def test_downgrading_props_takes_them_out_of_saved_scripts(db_engine):
    script = {"summary": "S", "music": {"needed": False}, "new_props": [{"id": "can"}],
              "shots": [{"id": "shot_01", "visual": "A", "props": ["can"]}, {"id": "shot_02", "visual": "B"}]}
    with db_engine.connect() as connection, connection.begin() as transaction:
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(text(
            "INSERT INTO scenes (project_id, number, next_shot_number, version) VALUES ('p', 1, 3, 1)"
        ))
        slot = connection.scalar(text(
            "INSERT INTO slots (project_id, scene_number, step) VALUES ('p', 1, 'script') RETURNING id"
        ))
        connection.execute(
            text("INSERT INTO takes (slot_id, number, content, content_hash, input_hash, prompt, source) "
                 "VALUES (:slot, 1, CAST(:content AS jsonb), 'h', 'h', '', 'generated')"),
            {"slot": slot, "content": json.dumps(script)},
        )

        command.downgrade(alembic_config(connection), "938628785b93")

        content = connection.scalar(text("SELECT content FROM takes WHERE slot_id = :slot"), {"slot": slot})
        assert content == {"summary": "S", "music": {"needed": False},
                           "shots": [{"id": "shot_01", "visual": "A"}, {"id": "shot_02", "visual": "B"}]}
        transaction.rollback()
