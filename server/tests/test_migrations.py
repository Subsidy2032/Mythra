import json

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import delete, inspect, select, text

from server.constants.ai_platforms import ModelType
from server.db.tables import Base, ModelRow, PlatformRow


def clear_catalog(connection):
    """Empty the catalog before downgrading. The test database's catalog was synced from the clients, which add models
    no migration knows, such as local/ltx-2.5-distilled: a migration's downgrade removes only its own rows, so deleting
    a platform it added fails while such a model still names it. Upgrading seeds the catalog again."""
    connection.execute(delete(ModelRow))
    connection.execute(delete(PlatformRow))


def test_migrations_match_the_table_definitions(db_engine):
    with db_engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == [], "server/db/tables.py changed without a migration; generate one with alembic"


def test_migrations_downgrade_and_upgrade_cleanly(db_engine):
    # One transaction, so a failure leaves the test database as it was.
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        clear_catalog(connection)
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

        clear_catalog(connection)
        command.downgrade(alembic_config(connection), "938628785b93")

        content = connection.scalar(text("SELECT content FROM takes WHERE slot_id = :slot"), {"slot": slot})
        assert content == {"summary": "S", "music": {"needed": False},
                           "shots": [{"id": "shot_01", "visual": "A"}, {"id": "shot_02", "visual": "B"}]}
        transaction.rollback()


def test_downgrading_project_sounds_takes_tracks_out_of_scripts_and_drops_effect_tracks(db_engine):
    script = {
        "summary": "S",
        "music": {"needed": True, "variation_of": "theme"},
        "ambience": {"needed": True, "track": "halls"},
        "shots": [
            {"id": "shot_01", "visual": "A", "sounds": [
                {"id": "sfx_01", "description": "Whisper", "start_seconds": 0, "duration_seconds": 1,
                 "track": "whisper"},
                {"id": "sfx_02", "description": "Thud", "start_seconds": 1, "duration_seconds": 1},
            ]},
            {"id": "shot_02", "visual": "B"},
        ],
    }
    with db_engine.connect() as connection, connection.begin() as transaction:
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(text(
            "INSERT INTO tracks (project_id, id, position, name, description, kind, media_key, content_hash, "
            "duration_seconds) VALUES ('p', 'theme', 0, 'Theme', '', 'music', 'k1', 'h', 1), "
            "('p', 'whisper', 1, 'Whisper', '', 'effect', 'k2', 'h', 1)"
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

        command.downgrade(alembic_config(connection), "46487366e96c")

        content = connection.scalar(text("SELECT content FROM takes WHERE slot_id = :slot"), {"slot": slot})
        assert content == {
            "summary": "S",
            "music": {"needed": True},
            "ambience": {"needed": True},
            "shots": [
                {"id": "shot_01", "visual": "A", "sounds": [
                    {"id": "sfx_01", "description": "Whisper", "start_seconds": 0, "duration_seconds": 1},
                    {"id": "sfx_02", "description": "Thud", "start_seconds": 1, "duration_seconds": 1},
                ]},
                {"id": "shot_02", "visual": "B"},
            ],
        }
        assert list(connection.scalars(text("SELECT id FROM tracks"))) == ["theme"]
        transaction.rollback()


def test_a_marked_speaker_moves_into_the_slots_settings_and_back(db_engine):
    mark = {"x": 0.5, "y": 0.32, "keyframe": 1}
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "70cfc4e3a3e8")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(text(
            "INSERT INTO scenes (project_id, number, next_shot_number, version) VALUES ('p', 1, 3, 1)"
        ))
        connection.execute(
            text("INSERT INTO slots (project_id, scene_number, step, shot, speaker) VALUES "
                 "('p', 1, 'lipsync', 'shot_01', CAST(:mark AS jsonb)), ('p', 1, 'lipsync', 'shot_02', NULL)"),
            {"mark": json.dumps(mark)},
        )
        settings = "SELECT shot, settings FROM slots ORDER BY shot"

        command.upgrade(config, "22b6d1d46ce0")
        assert list(connection.execute(text(settings))) == [("shot_01", {"speaker": mark}), ("shot_02", {})]

        command.downgrade(config, "70cfc4e3a3e8")
        assert list(connection.execute(text("SELECT shot, speaker FROM slots ORDER BY shot"))) == [
            ("shot_01", mark), ("shot_02", None),
        ]
        transaction.rollback()
