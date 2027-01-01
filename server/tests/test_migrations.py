import json

import pytest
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


def staged_scene(connection, number, shots_at, takes, *, charges=(), trashed_until=None, **slot):
    """A scene of project p whose script's shots are at these locations, and its staging's slot (selected, seed, error)
    with takes: each its place, and the take it was changed from, or None. charges: the take each call made, or None.
    Returns the slot's ID."""
    connection.execute(
        text("INSERT INTO scenes (project_id, number, position, next_shot_number, version, trashed_until) "
             "VALUES ('p', :number, :number, 9, 1, :trashed_until)"),
        {"number": number, "trashed_until": trashed_until})
    script = connection.scalar(text("INSERT INTO slots (project_id, scene_number, step, selected) "
                                    "VALUES ('p', :number, 'script', 1) RETURNING id"), {"number": number})
    staging = connection.scalar(
        text("INSERT INTO slots (project_id, scene_number, step, selected, seed, error) "
             "VALUES ('p', :number, 'staging', :selected, :seed, :error) RETURNING id"),
        {"number": number, "selected": None, "seed": None, "error": None, **slot})
    shots = [{"id": f"shot_{place:02}", "visual": "A", "location": at} for place, at in enumerate(shots_at, start=1)]
    add_take(connection, script, 1, {"shots": shots})
    for take, (place, changed) in enumerate(takes, start=1):
        made_from = [] if changed is None else [{"output": "staging", "take": changed}]
        add_take(connection, staging, take, {"location": place, "take": take},
                 [*made_from, {"output": f"set/location/{place}", "take": 1}])
    for take in charges:
        connection.execute(
            text("INSERT INTO charges (project_id, slot_id, step, take, kind, model, succeeded, cost) "
                 "VALUES ('p', :slot, 'staging', :take, 'take', 'm', true, 1)"), {"slot": staging, "take": take})
    return staging


def add_take(connection, slot, number, content, inputs=None):
    connection.execute(
        text("INSERT INTO takes (slot_id, number, content, content_hash, input_hash, prompt, source, inputs) VALUES "
             "(:slot, :number, CAST(:content AS jsonb), 'h', :input_hash, '', 'generated', CAST(:inputs AS jsonb))"),
        {"slot": slot, "number": number, "content": json.dumps(content), "input_hash": f"{slot}/{number}",
         "inputs": None if inputs is None else json.dumps(inputs)})


def stagings(connection):
    """Every staging slot by its scene and place: its take in use, its seed, its error, and its takes: each one's
    number, the number it was made with, and the staging it was changed from; and the take of each of its charges."""
    found = {}
    for slot in connection.execute(text("SELECT * FROM slots WHERE step = 'staging' ORDER BY id")).all():
        takes = connection.execute(
            text("SELECT number, content, inputs FROM takes WHERE slot_id = :slot ORDER BY number"), {"slot": slot.id})
        charges = connection.scalars(
            text("SELECT take FROM charges WHERE slot_id = :slot ORDER BY take"), {"slot": slot.id}).all()
        found[slot.scene_number, slot.asset_id] = (slot.selected, slot.seed, slot.error, [
            (take.number, take.content["take"], [
                (each["output"], each["take"]) for each in take.inputs or [] if each["output"].startswith("staging")])
            for take in takes], charges)
        assert (slot.asset_kind is None) == (slot.asset_id is None)
    return found


def staged_project(connection):
    """Project p, staged in 3D, with a town and an inn."""
    connection.execute(text(
        "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
        "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
    ))
    connection.execute(text("INSERT INTO locations (project_id, id, position, name, description) "
                            "VALUES ('p', 'town', 0, 'Town', ''), ('p', 'inn', 1, 'Inn', '')"))


def test_stagings_move_to_their_places_and_back(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "7e2c5a9d1b84")
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('p', 'P', 'P', '', '16:9', '{}', 1)"
        ))
        connection.execute(text(
            "INSERT INTO locations (project_id, id, position, name, description) "
            "VALUES ('p', 'town', 0, 'Town', ''), ('p', 'inn', 1, 'Inn', ''), ('p', 'pier', 2, 'Pier', '')"))
        connection.execute(text("INSERT INTO slots (project_id, step, asset_kind, asset_id, settings) "
                                "VALUES ('p', 'set', 'location', 'pier', '{\"needed\": false}')"))
        # Staged at the town and the inn by turns, one of them changed from the other's; the town's third take is used.
        first = staged_scene(connection, 1, ["town", "inn", "town"],
                             [("town", None), ("inn", None), ("town", 1), ("inn", 3)], selected=3, seed=7,
                             charges=[1, 2, 2, None])
        # Its shots have moved to the inn since, where staging it failed.
        staged_scene(connection, 2, ["inn"], [("town", None)], selected=1, seed=5, error="Too few cameras")
        # Never staged: where it's to be, where that place's set is turned off, and nowhere.
        staged_scene(connection, 3, ["town"], [], error="Too few cameras", charges=[None])
        staged_scene(connection, 4, ["pier"], [], seed=3)
        staged_scene(connection, 5, [None], [], seed=3)
        # In the trash, staged at a location deleted since.
        staged_scene(connection, 6, ["harbour"], [("harbour", None)], selected=1, trashed_until="2027-01-30")
        connection.execute(text(
            "INSERT INTO jobs (project_id, scene_number, kind, step, params) VALUES "
            "('p', 1, 'change_take', 'staging', '{\"take\": 2}'), ('p', 1, 'run', 'staging', '{}')"))
        before = stagings(connection)
        hashes = "SELECT input_hash FROM takes ORDER BY input_hash"
        made_from = connection.scalars(text(hashes)).all()

        command.upgrade(config, "3b7d9e1c5a28")

        assert stagings(connection) == {
            (1, "town"): (3, 7, None, [(1, 1, []), (3, 3, [("staging/location/town", 1)])], [1, None]),
            (1, "inn"): (None, 7, None, [(2, 2, []), (4, 4, [("staging/location/town", 3)])], [2, 2]),
            (2, "town"): (1, 5, None, [(1, 1, [])], []),
            (2, "inn"): (None, 5, "Too few cameras", [], []),
            (3, "town"): (None, None, "Too few cameras", [], [None]),
            (4, "pier"): (None, 3, None, [], []),
            (6, "harbour"): (1, None, None, [(1, 1, [])], []),
        }
        assert connection.scalars(text(hashes)).all() == made_from
        jobs = "SELECT asset_kind, asset_id, params FROM jobs ORDER BY id"
        assert list(connection.execute(text(jobs))) == [("location", "inn", {"take": 2}), (None, None, {})]

        command.downgrade(config, "7e2c5a9d1b84")

        del before[5, None]
        assert stagings(connection) == before
        assert connection.scalars(text(hashes)).all() == made_from
        assert list(connection.execute(text(jobs))) == [(None, None, {"take": 2}), (None, None, {})]

        # Once both places have another take, two of the same number go back with one of their own.
        command.upgrade(config, "3b7d9e1c5a28")
        by_place = "SELECT asset_id, id FROM slots WHERE step = 'staging' AND scene_number = 1"
        slots = {row.asset_id: row.id for row in connection.execute(text(by_place))}
        add_take(connection, slots["town"], 4, {"location": "town", "take": 5})
        add_take(connection, slots["inn"], 5, {"location": "inn", "take": 6},
                 [{"output": "staging/location/inn", "take": 4}])
        connection.execute(text("INSERT INTO charges (project_id, slot_id, step, take, kind, model, succeeded) "
                                "VALUES ('p', :slot, 'staging', 4, 'take', 'm', true)"), {"slot": slots["inn"]})
        connection.execute(text("UPDATE slots SET seed = 9 WHERE id = :slot"), {"slot": slots["inn"]})
        connection.execute(text(
            "INSERT INTO jobs (project_id, scene_number, kind, step, asset_kind, asset_id, params, progress) VALUES "
            "('p', 1, 'change_take', 'staging', 'location', 'inn', '{\"take\": 4}', '[]'), "
            "('p', 1, 'run', 'staging', NULL, NULL, "
            " '{\"only\": {\"model\": \"m\", \"outputs\": [{\"location\": \"town\"}]}}', "
            " '[{\"step\": \"staging\", \"scene\": 1, \"asset_kind\": \"location\", \"asset_id\": \"town\"}]')"))

        command.downgrade(config, "7e2c5a9d1b84")

        assert slots["town"] == first
        assert stagings(connection)[1, None] == (3, 7, None, [
            (1, 1, []), (2, 2, []), (3, 3, [("staging", 1)]), (4, 5, []), (5, 6, [("staging", 6)]),
            (6, 4, [("staging", 3)]),
        ], [1, 2, 2, 6, None])
        assert list(connection.execute(text(jobs)))[2:] == [
            (None, None, {"take": 6}), (None, None, {"only": {"model": "m", "outputs": [{}]}})]
        assert connection.scalars(text("SELECT progress FROM jobs ORDER BY id")).all()[3] == [
            {"step": "staging", "scene": 1}]
        transaction.rollback()


def drawn_scene(connection, project, number, shots, stagings=(), trashed_until=None):
    """A scene with a script of these shots, each with its location, whether it has a keyframe in use, and what else the
    script says of it; and a staging in use, its only take, at each of these locations."""
    connection.execute(
        text("INSERT INTO scenes (project_id, number, position, next_shot_number, version, trashed_until) "
             "VALUES (:project, :number, :number, 9, 1, :trashed_until)"),
        {"project": project, "number": number, "trashed_until": trashed_until})
    add_slot = text("INSERT INTO slots (project_id, scene_number, step, shot, asset_kind, asset_id, selected) VALUES "
                    "(:project, :number, :step, :shot, :kind, :place, 1) RETURNING id")
    of_it = {"project": project, "number": number, "shot": None, "kind": None, "place": None}
    script = []
    for index, (location, drawn, says) in enumerate(shots, start=1):
        script.append({"id": f"shot_{index:02}", "visual": "A", "location": location, **says})
        if drawn:
            connection.execute(add_slot, of_it | {"step": "keyframe", "shot": f"shot_{index:02}"})
    add_take(connection, connection.scalar(add_slot, of_it | {"step": "script"}), 1, {"shots": script})
    for place in stagings:
        slot = connection.scalar(add_slot, of_it | {"step": "staging", "kind": "location", "place": place})
        add_take(connection, slot, 1, {"location": place})


def test_each_place_is_written_down_as_its_drawn_now(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "3b7d9e1c5a28")
        in_3d = '{"staging": "three_d"}'
        for project, choices, trashed in (("p", in_3d, None), ("script", "{}", None), ("old", in_3d, "2027-01-30")):
            connection.execute(text(
                "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version, "
                "workflow_choices, trashed_until) VALUES (:id, 'P', 'P', '', '16:9', '{}', 1, "
                "CAST(:choices AS jsonb), :trashed)"), {"id": project, "choices": choices, "trashed": trashed})
            connection.execute(text(
                "INSERT INTO locations (project_id, id, position, name, description) "
                "VALUES (:id, 'town', 0, 'Town', ''), (:id, 'inn', 1, 'Inn', ''), (:id, 'pier', 2, 'Pier', '')"),
                {"id": project})
        connection.execute(text("INSERT INTO slots (project_id, step, asset_kind, asset_id, settings) "
                                "VALUES ('p', 'set', 'location', 'pier', '{\"needed\": false}')"))
        drawn, undrawn = ("town", True, {}), ("town", False, {})
        # Staged in the town, with a shot elsewhere. Most shots are at a place whose set is turned off, or aren't drawn.
        drawn_scene(connection, "p", 1, [
            ("pier", True, {}), ("pier", True, {}), ("inn", True, {"crop": True}), ("inn", True, {"keyframe": False}),
            ("inn", True, {}), drawn, drawn], ["town"])
        # Staged, with nothing drawn from it yet, and with one shot drawn of two; the other place isn't drawn at all.
        drawn_scene(connection, "p", 2, [undrawn, undrawn], ["town"])
        drawn_scene(connection, "p", 3, [drawn, undrawn, undrawn, ("inn", False, {})], ["town"])
        # Moved to the inn since it was staged in the town, which has a shot left.
        drawn_scene(connection, "p", 4, [drawn, ("inn", True, {}), ("inn", True, {})], ["town", "inn"])
        # In the trash, by itself or with its project; and in a project that isn't staged, though it was once.
        drawn_scene(connection, "p", 5, [drawn, drawn, ("inn", True, {})], ["town"], trashed_until="2027-01-30")
        drawn_scene(connection, "old", 1, [drawn], ["town"])
        drawn_scene(connection, "script", 1, [drawn, ("inn", True, {})], ["town"])
        # Turned on by someone at a second place, in newer code that ran before this did.
        drawn_scene(connection, "p", 6, [drawn, drawn, ("inn", True, {})], ["inn"])
        connection.execute(text("UPDATE slots SET settings = '{\"needed\": true}' "
                                "WHERE step = 'staging' AND scene_number = 6"))
        rows = ("SELECT project_id, scene_number, asset_id, settings, selected, selected_before_skip, "
                "skipped_hash IS NOT NULL FROM slots WHERE step = 'staging' ORDER BY project_id, scene_number, id")
        before = list(connection.execute(text(rows)))

        # While a worker is making something, it stops and changes nothing.
        connection.execute(text("INSERT INTO jobs (project_id, scene_number, kind, step, status, heartbeat_at) "
                                "VALUES ('p', 1, 'run', 'staging', 'running', now())"))
        with pytest.raises(RuntimeError, match="Stop the API and the worker first"):
            command.upgrade(config, "6c1f8b4e2a97")
        connection.execute(text("UPDATE jobs SET status = 'succeeded'"))

        command.upgrade(config, "6c1f8b4e2a97")

        unsaid, elsewhere = {}, {"needed": False}
        assert list(connection.execute(text(rows))) == [
            ("old", 1, "town", unsaid, 1, None, False),
            ("p", 1, "town", unsaid, 1, None, False), ("p", 1, "inn", elsewhere, None, None, False),
            ("p", 2, "town", unsaid, 1, None, False),
            ("p", 3, "town", unsaid, 1, None, False),
            ("p", 4, "town", elsewhere, 1, None, False), ("p", 4, "inn", unsaid, 1, None, False),
            ("p", 5, "town", unsaid, 1, None, False), ("p", 5, "inn", elsewhere, None, None, False),
            ("p", 6, "inn", {"needed": True}, 1, None, False),
            ("script", 1, "town", unsaid, 1, None, False),
        ]

        command.downgrade(config, "3b7d9e1c5a28")
        # What was said is forgotten.
        assert list(connection.execute(text(rows))) == [
            (project, scene, place, {}, *rest) for project, scene, place, _, *rest in before]
        transaction.rollback()


def test_a_scene_staged_again_by_newer_code_before_the_migration_loses_nothing(db_engine):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "7e2c5a9d1b84")
        staged_project(connection)
        staged_scene(connection, 1, ["town"], [("town", None), ("town", 1), ("inn", None)], selected=2, seed=7,
                     charges=[1, 2, 3])
        again = connection.scalar(text(
            "INSERT INTO slots (project_id, scene_number, step, asset_kind, asset_id, selected) "
            "VALUES ('p', 1, 'staging', 'location', 'town', 1) RETURNING id"))
        add_take(connection, again, 1, {"location": "town", "take": 4})
        connection.execute(text("INSERT INTO jobs (project_id, scene_number, kind, step, params) VALUES "
                                "('p', 1, 'change_take', 'staging', '{\"take\": 2}')"))

        command.upgrade(config, "3b7d9e1c5a28")

        # The newer one is in use, where the scene is staged, and the older ones have numbers after it.
        assert stagings(connection) == {
            (1, "town"): (1, None, None, [(1, 4, []), (2, 2, [("staging/location/town", 4)]), (4, 1, [])], [2, 4]),
            (1, "inn"): (None, None, None, [(3, 3, [])], [3]),
        }
        [job] = connection.execute(text("SELECT asset_id, params FROM jobs"))
        assert job == ("town", {"take": 2})
        transaction.rollback()


def test_a_staging_goes_where_its_scene_is_staged(db_engine):
    """A slot without takes says by its error and seed which place the migration takes the scene to be staged at."""
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "7e2c5a9d1b84")
        staged_project(connection)
        script = "SELECT id FROM slots WHERE step = 'script' AND scene_number = :scene"

        def scripts(scene, *versions, selected=1):
            """A scene with these scripts, each its shots, and a staging that has only a seed."""
            staged_scene(connection, scene, [], [], seed=scene)
            slot = connection.scalar(text(script), {"scene": scene})
            connection.execute(text("DELETE FROM takes WHERE slot_id = :slot"), {"slot": slot})
            for number, shots in enumerate(versions, start=1):
                add_take(connection, slot, number, {"shots": shots})
            connection.execute(text("UPDATE slots SET selected = :selected WHERE id = :slot"),
                               {"slot": slot, "selected": selected})

        town, inn = {"location": "town"}, {"location": "inn"}
        # Cropped shots, and those without a keyframe of their own, aren't staged.
        scripts(1, [town, {**inn, "crop": True}, {**inn, "keyframe": False}])
        # The script in use, not the newest.
        scripts(2, [inn], [town])
        # None of whose shots is at a place any more: as in the script before it.
        scripts(3, [town], [{}], selected=2)
        # Skipped since: the take that was in use says where.
        skipped = staged_scene(connection, 4, ["town"], [("inn", None), ("town", None)])
        connection.execute(text("UPDATE slots SET selected_before_skip = 1 WHERE id = :slot"), {"slot": skipped})

        command.upgrade(config, "3b7d9e1c5a28")

        placed = text("SELECT scene_number, asset_id FROM slots WHERE step = 'staging' ORDER BY scene_number, id")
        assert list(connection.execute(placed)) == [(1, "town"), (2, "inn"), (3, "town"), (4, "inn"), (4, "town")]
        before_skip = text("SELECT selected_before_skip FROM slots WHERE id = :slot")
        assert connection.scalar(before_skip, {"slot": skipped}) == 1
        transaction.rollback()


@pytest.mark.parametrize("revision", ["3b7d9e1c5a28", "7e2c5a9d1b84"])
def test_stagings_dont_move_while_a_worker_is_making_something(db_engine, revision):
    with db_engine.connect() as connection, connection.begin() as transaction:
        config = alembic_config(connection)
        command.downgrade(config, "7e2c5a9d1b84")
        staged_project(connection)
        staged_scene(connection, 1, ["town"], [("town", None)], selected=1)
        # Nothing of another project that's to be staged is made yet but what's under way.
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version, "
            "workflow_choices) VALUES ('r', 'R', 'R', '', '16:9', '{}', 1, '{\"staging\": \"three_d\"}')"))
        move = command.upgrade
        if revision == "7e2c5a9d1b84":
            command.upgrade(config, "3b7d9e1c5a28")
            move = command.downgrade
        before = stagings(connection)
        connection.execute(text("INSERT INTO jobs (project_id, kind, params, status, heartbeat_at) "
                                "VALUES ('p', 'run_all', '{}', 'running', now())"))

        for project in ("p", "r"):
            connection.execute(text("UPDATE jobs SET project_id = :project"), {"project": project})
            with pytest.raises(RuntimeError, match="docker compose stop api worker"):
                move(config, revision)
            assert stagings(connection) == before

        # Its worker was killed long ago. Another one makes something in a project that isn't staged.
        connection.execute(text("UPDATE jobs SET heartbeat_at = now() - interval '10 minutes'"))
        connection.execute(text(
            "INSERT INTO projects (id, title, premise, style, aspect_ratio, narrator_voices, version) "
            "VALUES ('q', 'Q', 'Q', '', '16:9', '{}', 1)"))
        connection.execute(text("INSERT INTO jobs (project_id, kind, params, status, heartbeat_at) "
                                "VALUES ('q', 'make_film', '{}', 'running', now())"))
        move(config, revision)
        assert stagings(connection) != before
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
