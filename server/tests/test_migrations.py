import json

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from conftest import alembic_config
from sqlalchemy import delete, inspect, select, text

from server.constants.ai_platforms import ModelType
from server.db.tables import Base, ModelRow, PlatformRow
from server.production.models import Editing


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
            "INSERT INTO scenes (project_id, number, position, next_shot_number, version) VALUES ('p', 1, 1, 3, 1)"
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
            "INSERT INTO scenes (project_id, number, position, next_shot_number, version) VALUES ('p', 1, 1, 3, 1)"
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


def test_edits_move_onto_the_video_takes_in_use_and_back(db_engine):
    old = {
        "shots": {
            "shot_01": {"trim_start_seconds": 0.5, "trim_end_seconds": 0, "line_gain_db": -3},
            # Lip-synced: its edit goes to the video take its lip sync was made from, not the video take selected.
            "shot_02": {"trim_start_seconds": 0, "trim_end_seconds": 1, "line_gain_db": 0},
            # No video yet, so nothing for its edit to belong to.
            "shot_03": {"trim_start_seconds": 1, "trim_end_seconds": 0, "line_gain_db": 0},
        },
        "effects": {
            "sfx_01": {"trim_start_seconds": 0, "trim_end_seconds": 0.5, "fade_out_seconds": 0, "gain_db": 2,
                       "removed": False},
            "sfx_02": {"trim_start_seconds": 0, "trim_end_seconds": 0, "fade_out_seconds": 0, "gain_db": 0,
                       "removed": True},
        },
        "cuts": {"shot_02": {"kind": "dissolve", "seconds": 0.5}},
    }
    script = {"summary": "S", "music": {"needed": False}, "shots": [
        {"id": "shot_01", "visual": "A", "sounds": [
            {"id": "sfx_01", "description": "Thud", "start_seconds": 0, "duration_seconds": 1}]},
        {"id": "shot_02", "visual": "B", "sounds": [
            {"id": "sfx_02", "description": "Door", "start_seconds": 1, "duration_seconds": 1}]},
        {"id": "shot_03", "visual": "C"},
    ]}
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        clear_catalog(connection)
        command.downgrade(config, "8f3a61c2d4e7")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(
            text("INSERT INTO scenes (project_id, number, next_shot_number, version, editing) "
                 "VALUES ('p', 1, 4, 1, CAST(:editing AS jsonb))"),
            {"editing": json.dumps(old)},
        )
        # (step, shot, selected take, how many takes, what the selected take was made from)
        slots = [
            ("script", None, 1, 1, None),
            ("video", "shot_01", 2, 2, None),
            ("video", "shot_02", 3, 3, None),
            ("lipsync", "shot_02", 1, 1, [{"output": "video/shot_02", "take": 2}]),
        ]
        for step, shot_id, selected, takes, inputs in slots:
            slot = connection.scalar(
                text("INSERT INTO slots (project_id, scene_number, step, shot, selected) "
                     "VALUES ('p', 1, :step, :shot, :selected) RETURNING id"),
                {"step": step, "shot": shot_id, "selected": selected},
            )
            for number in range(1, takes + 1):
                connection.execute(
                    text("INSERT INTO takes (slot_id, number, media_key, content, content_hash, input_hash, prompt, "
                         "source, inputs) VALUES (:slot, :number, :media, CAST(:content AS jsonb), 'h', 'h', '', "
                         "'generated', CAST(:inputs AS jsonb))"),
                    {"slot": slot, "number": number, "media": None if step == "script" else "k",
                     "content": json.dumps(script) if step == "script" else None,
                     "inputs": json.dumps(inputs) if number == selected else None},
                )
        editing = "SELECT editing FROM scenes WHERE project_id = 'p'"

        command.upgrade(config, "05a3a56f3fa9")
        assert connection.scalar(text(editing)) == {
            "cuts": {"shot_02": {"kind": "dissolve", "seconds": 0.5}},
            "shots": {
                "shot_01": {"2": {"trim_start_seconds": 0.5, "line_gain_db": -3,
                                  "effects": {"sfx_01": {"trim_end_seconds": 0.5, "gain_db": 2}}}},
                "shot_02": {"2": {"trim_end_seconds": 1, "effects": {"sfx_02": {"removed": True}}}},
            },
        }

        command.downgrade(config, "8f3a61c2d4e7")
        assert connection.scalar(text(editing)) == {
            "cuts": {"shot_02": {"kind": "dissolve", "seconds": 0.5}},
            "shots": {"shot_01": {"trim_start_seconds": 0.5, "line_gain_db": -3}, "shot_02": {"trim_end_seconds": 1}},
            "effects": {"sfx_01": {"trim_end_seconds": 0.5, "gain_db": 2}, "sfx_02": {"removed": True}},
        }
        transaction.rollback()


def test_a_scene_without_edits_loses_its_empty_effects(db_engine):
    # As the editor saved a scene before edits belonged to takes, with nothing edited.
    old = {"cuts": {}, "shots": {}, "effects": {}, "ending": {"fade_seconds": 1.0, "black_seconds": 0.0}}
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        clear_catalog(connection)
        command.downgrade(config, "8f3a61c2d4e7")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(
            text("INSERT INTO scenes (project_id, number, next_shot_number, version, editing) "
                 "VALUES ('p', 1, 1, 1, CAST(:editing AS jsonb))"),
            {"editing": json.dumps(old)},
        )
        editing = "SELECT editing FROM scenes WHERE project_id = 'p'"
        expected = {"cuts": {}, "ending": {"fade_seconds": 1.0, "black_seconds": 0.0}}

        command.upgrade(config, "05a3a56f3fa9")
        assert connection.scalar(text(editing)) == expected

        # A database upgraded before edits_by_take dropped it still has it, until the migration after.
        connection.execute(
            text("UPDATE scenes SET editing = CAST(:editing AS jsonb)"), {"editing": json.dumps(old)},
        )
        command.upgrade(config, "b6e2d47a9c13")
        assert connection.scalar(text(editing)) == {**expected, "shots": {}}
        Editing.model_validate(connection.scalar(text(editing)))
        transaction.rollback()


def test_the_end_frame_uses_the_keyframes_model(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "e3a8c51f7d20")
        platform, model = connection.execute(text("SELECT platform, id FROM models WHERE type = 'image' LIMIT 1")).one()
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(
            text("INSERT INTO model_choices (project_id, step, platform, model_id) VALUES ('p', 'keyframe', :p, :m)"),
            {"p": platform, "m": model},
        )
        choices = "SELECT step, platform, model_id FROM model_choices WHERE project_id = 'p' ORDER BY step"

        command.upgrade(config, "5b9f2c7e1d34")
        assert list(connection.execute(text(choices))) == [
            ("end_frame", platform, model), ("keyframe", platform, model),
        ]

        command.downgrade(config, "e3a8c51f7d20")
        assert list(connection.execute(text(choices))) == [("keyframe", platform, model)]
        transaction.rollback()


def test_a_change_jobs_columns_become_its_params(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        clear_catalog(connection)
        command.downgrade(config, "c3d8e2a51f60")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        references = json.dumps([{"output": "keyframe/shot_01", "take": 2}])
        connection.execute(
            text("INSERT INTO jobs (project_id, kind, step, take, change, \"references\") "
                 "VALUES ('p', 'change_take', 'video', 1, 'Slower', CAST(:references AS jsonb)), "
                 "('p', 'run_all', NULL, NULL, NULL, '[]')"),
            {"references": references},
        )

        command.upgrade(config, "head")

        params = connection.scalars(text("SELECT params FROM jobs ORDER BY id")).all()
        assert params == [
            {"take": 1, "change": "Slower", "references": [{"output": "keyframe/shot_01", "take": 2}]}, {},
        ]
        transaction.rollback()


def test_takes_from_before_say_nothing_of_what_theyre_based_on(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "c1f47a9e2b63")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(text(
            "INSERT INTO scenes (project_id, number, position, next_shot_number, version) VALUES ('p', 1, 1, 1, 1)"
        ))
        slot = connection.scalar(text(
            "INSERT INTO slots (project_id, scene_number, step) VALUES ('p', 1, 'staging') RETURNING id"
        ))
        takes = ("INSERT INTO takes (slot_id, number, content, content_hash, input_hash, prompt, source) "
                 "VALUES (:slot, :number, '{}', 'h', 'before', '', 'generated')")
        connection.execute(text(takes), {"slot": slot, "number": 1})

        command.upgrade(config, "7e2c5a9d1b84")
        saved = "SELECT number, input_hash, based_on FROM takes ORDER BY number"
        assert list(connection.execute(text(saved))) == [(1, "before", None)]
        connection.execute(text(takes), {"slot": slot, "number": 2})
        connection.execute(text("UPDATE takes SET based_on = '{\"takes\": []}' WHERE number = 2"))

        command.downgrade(config, "c1f47a9e2b63")
        assert list(connection.execute(text("SELECT number, input_hash FROM takes ORDER BY number"))) == [
            (1, "before"), (2, "before"),
        ]
        transaction.rollback()


def test_scenes_keep_the_order_of_their_numbers_when_they_get_places(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "9c4e7a1f2d58")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        # Not in the order they're in, one of them in the trash.
        for number, trashed_until in ((1, None), (4, None), (3, "2027-01-30"), (2, None)):
            connection.execute(
                text("INSERT INTO scenes (project_id, number, next_shot_number, version, trashed_until) "
                     "VALUES ('p', :number, 1, 1, :trashed_until)"),
                {"number": number, "trashed_until": trashed_until},
            )

        command.upgrade(config, "5d8b3c1e7a42")
        by_position = "SELECT number FROM scenes WHERE project_id = 'p' ORDER BY position"
        assert connection.scalars(text(by_position)).all() == [1, 2, 3, 4]

        command.downgrade(config, "9c4e7a1f2d58")
        columns = "SELECT column_name FROM information_schema.columns WHERE table_name = 'scenes'"
        assert "position" not in connection.scalars(text(columns)).all()
        transaction.rollback()
