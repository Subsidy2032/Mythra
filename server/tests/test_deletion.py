import logging

import pytest
from conftest import KIT_MODELS, states
from sqlalchemy import func, select

from server.db.tables import CharacterRow, LocationRow, ModelChoiceRow, SceneRow, SlotRow, TakeRow
from server.logs import ROOT_LOGGER
from server.production import models
from server.production.media import MediaStore
from server.production.pipeline import STEPS
from server.production.store import ConcurrentEditError, ProjectNotFoundError, SceneNotFoundError
from server.production.target import Target


def kit_project(pipeline, title):
    project = pipeline.create_project(title, "A premise")
    for step in (step for step in STEPS if step.MODEL_TYPE):
        model = next(model for model in KIT_MODELS if model.type is step.MODEL_TYPE)
        pipeline.set_model(project.id, step.NAME, model.platform, model.id)
    return project.id


def produce_scene(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run_all(project_id, scene)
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

    with pytest.raises(ProjectNotFoundError):
        pipeline.load_project(project_id)
    assert set(rows(db_sessions, project_id).values()) == {0}
    assert media_keys(store, project_id) == []
    assert not store.media.path(project_id).exists()
    assert (rows(db_sessions, other), media_keys(store, other)) == (other_rows, other_media)


def test_deleting_a_missing_project_fails(pipeline):
    with pytest.raises(ProjectNotFoundError):
        pipeline.delete_project("missing")


def test_a_deleted_project_id_can_be_used_again(pipeline, project_id):
    pipeline.delete_project(project_id)
    assert pipeline.create_project("Test Movie", "A new premise").id == project_id


# Scenes


def test_deleting_a_scene_keeps_the_other_scenes_and_the_bible(pipeline, store, project_id):
    first, second, third = (produce_scene(pipeline, project_id) for _ in range(3))
    kept_states = {scene: states(pipeline, project_id, scene) for scene in (first, third)}
    kept_media = media_keys(store, f"{project_id}/scenes/001") + media_keys(store, f"{project_id}/scenes/003")
    assets = media_keys(store, f"{project_id}/assets")
    characters = pipeline.load_project(project_id).characters

    pipeline.delete_scene(project_id, second)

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
    pipeline.delete_project(project_id)

    deleted = {record.getMessage(): record.fields for record in caplog.records if "deleted" in record.getMessage()}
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
