import logging

import pytest
from conftest import kit_png, kit_project, produce, states, wav
from sqlalchemy import func, select

from server.db.tables import CharacterRow, LocationRow, ModelChoiceRow, SceneRow, SlotRow, TakeRow
from server.logs import ROOT_LOGGER
from server.production import models
from server.production.media import MediaStore
from server.production.store import ConcurrentEditError, ProjectNotFoundError, SceneNotFoundError
from server.production.target import Target


def produce_scene(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def rows(db_sessions, project_id):
    """How many rows of each kind belong to a project."""
    with db_sessions() as session:
        counts = {
            table.__tablename__: session.scalar(
                select(func.count()).select_from(table).where(table.project_id == project_id)
            )
            for table in (CharacterRow, LocationRow, ModelChoiceRow, SceneRow, SlotRow)
        }
        counts["takes"] = session.scalar(
            select(func.count()).select_from(TakeRow).join(SlotRow).where(SlotRow.project_id == project_id)
        )
    return counts


def media_keys(store, prefix):
    return [key for key in store.media.keys() if key.startswith(prefix + "/")]


# Projects


def test_deleting_a_project_removes_everything_it_owns(pipeline, store, db_sessions, project_id):
    other = kit_project(pipeline, "Other Movie")
    produce_scene(pipeline, project_id)
    produce_scene(pipeline, other)
    other_rows, other_media = rows(db_sessions, other), media_keys(store, other)
    assert media_keys(store, project_id)

    pipeline.delete_project(project_id)
    pipeline.delete_project_for_good(project_id)

    with pytest.raises(ProjectNotFoundError):
        pipeline.load_project(project_id)
    assert set(rows(db_sessions, project_id).values()) == {0}
    assert media_keys(store, project_id) == []
    assert not store.media.path(project_id).exists()
    assert (rows(db_sessions, other), media_keys(store, other)) == (other_rows, other_media)


def test_deleting_a_missing_project_fails(pipeline):
    with pytest.raises(ProjectNotFoundError):
        pipeline.delete_project("missing")


# The bible


def test_deleting_an_entry_removes_its_images_and_frees_its_tracks(pipeline, store, db_sessions, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.add_location(project_id, "Town", "Dusty")
    for image in (None, "side_view"):
        pipeline.upload_asset(project_id, "character", "hero", kit_png("hero"), image=image)
    pipeline.upload_asset(project_id, "location", "town", kit_png("town"))
    pipeline.add_track(project_id, "Theme", wav(), owner=models.Owner(kind="character", id="hero"))

    pipeline.delete_entry(project_id, "character", "hero")

    project = pipeline.load_project(project_id)
    assert (project.characters, [location.id for location in project.locations]) == ([], ["town"])
    assert project.track("theme").owner is None
    assert media_keys(store, f"{project_id}/assets/character") == []
    assert len(media_keys(store, f"{project_id}/assets/location/town")) == 1
    with db_sessions() as session:
        assert session.scalars(select(SlotRow.asset_id).where(SlotRow.project_id == project_id)).all() == ["town"]
    with pytest.raises(LookupError, match="No character 'hero'"):
        pipeline.delete_entry(project_id, "character", "hero")


def test_scripts_and_shots_that_use_a_deleted_entry_go_stale_and_say_why(pipeline, project_id):
    # The kit's script adds the hero and the town; the hero speaks in the second shot.
    scene = produce_scene(pipeline, project_id)

    pipeline.delete_entry(project_id, "character", "hero")

    statuses = {(status.step, status.target.shot): status for status in pipeline.status(project_id, scene)}
    assert (statuses[("voice", "shot_02")].state, statuses[("voice", "shot_02")].message) == (
        "stale", "Unknown speaker 'hero'",
    )
    assert statuses[("keyframe", "shot_02")].state == "stale"
    assert "character hero" in statuses[("keyframe", "shot_02")].message
    assert statuses[("reference_image", None)].message == "No character 'hero' in the bible"
    assert statuses[("keyframe", "shot_01")].state == "done"
    assert (statuses[("script", None)].state, statuses[("script", None)].message) == (
        "stale", "The script uses character 'hero', which was deleted",
    )


def test_a_script_isnt_stale_for_what_it_doesnt_use(pipeline, project_id):
    pipeline.add_location(project_id, "Harbour", "A grey harbour")
    scene = produce_scene(pipeline, project_id)

    pipeline.delete_entry(project_id, "location", "harbour")

    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}


def test_script_uses_lists_the_scenes_that_use_each_thing(pipeline, project_id):
    first, second = produce_scene(pipeline, project_id), produce_scene(pipeline, project_id)
    pipeline.new_scene(project_id)  # No script yet.

    uses = {(use.kind, use.id): used_by.scenes for use, used_by in pipeline.script_uses(project_id)}

    # The kit's script shows the town in both shots, and the hero speaks in the second.
    assert uses == {("location", "town"): [first, second], ("character", "hero"): [first, second]}


def test_api_script_uses(client, pipeline, project_id):
    scene = produce_scene(pipeline, project_id)
    uses = client.get(f"/projects/{project_id}/script-uses").json()
    assert {"kind": "character", "id": "hero", "image": None, "as_kind": None, "scenes": [scene], "trashed": []} in uses
    assert client.get("/projects/missing/script-uses").status_code == 404


# Scenes


def test_deleting_a_scene_keeps_the_other_scenes_and_the_bible(pipeline, store, project_id):
    first, second, third = (produce_scene(pipeline, project_id) for _ in range(3))
    kept_states = {scene: states(pipeline, project_id, scene) for scene in (first, third)}
    kept_media = media_keys(store, f"{project_id}/scenes/001") + media_keys(store, f"{project_id}/scenes/003")
    assets = media_keys(store, f"{project_id}/assets")
    characters = pipeline.load_project(project_id).characters

    pipeline.delete_scene(project_id, second)
    pipeline.delete_scene_for_good(project_id, second)

    assert pipeline.scenes(project_id) == [first, third]
    assert media_keys(store, f"{project_id}/scenes/002") == []
    assert {scene: states(pipeline, project_id, scene) for scene in (first, third)} == kept_states
    assert media_keys(store, f"{project_id}/scenes/001") + media_keys(store, f"{project_id}/scenes/003") == kept_media
    assert media_keys(store, f"{project_id}/assets") == assets
    assert pipeline.load_project(project_id).characters == characters


def test_new_scenes_number_after_the_highest_remaining(pipeline, project_id):
    for _ in range(3):
        pipeline.new_scene(project_id)
    pipeline.delete_scene(project_id, 2)
    assert pipeline.new_scene(project_id) == 4


def test_deleting_a_missing_scene_fails(pipeline, project_id):
    with pytest.raises(SceneNotFoundError):
        pipeline.delete_scene(project_id, 1)


def test_saving_a_scene_deleted_meanwhile_fails_and_discards_its_media(pipeline, store, project_id):
    scene = pipeline.new_scene(project_id)
    copy = store.load_scene(project_id, scene)
    pipeline.delete_scene(project_id, scene)

    take = store.add_take(project_id, "voice", Target.for_shot(scene, "shot_01"),
                          copy.slots.setdefault("voice/shot_01", models.Slot()), data=b"late", extension=".mp3",
                          input_hash="h")
    with pytest.raises(ConcurrentEditError, match="deleted"):
        store.save_scene(project_id, copy)
    assert not store.media_path(take).exists()


def test_deletions_are_logged(pipeline, project_id, caplog):
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    produce_scene(pipeline, project_id)
    pipeline.delete_scene(project_id, 1)
    pipeline.restore_scene(project_id, 1)
    pipeline.delete_scene(project_id, 1)
    pipeline.delete_scene_for_good(project_id, 1)
    pipeline.delete_project(project_id)
    pipeline.restore_project(project_id)
    pipeline.delete_project(project_id)
    pipeline.delete_project_for_good(project_id)

    logged = {record.getMessage(): record.fields for record in caplog.records}
    assert logged["scene put in the trash"]["scene"] == logged["scene restored"]["scene"] == 1
    assert logged["project put in the trash"]["project"] == logged["project restored"]["project"] == project_id
    deleted = {message: fields for message, fields in logged.items() if "deleted" in message}
    assert deleted["scene deleted"]["scene"] == 1 and deleted["scene deleted"]["files"] > 0
    assert deleted["project deleted"]["project"] == project_id and deleted["project deleted"]["files"] > 0


# Media folders


def test_the_whole_media_folder_is_never_deleted(tmp_path):
    media = MediaStore(tmp_path)
    for key in ("", "."):
        with pytest.raises(ValueError):
            media.delete_folder(key)


def test_deleting_a_missing_media_folder_removes_nothing(tmp_path):
    assert MediaStore(tmp_path).delete_folder("no-such-project") == 0
