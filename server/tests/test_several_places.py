"""A scene staged in 3D whose shots are at more than one place (server/production/steps/staged.py): what was drawn
without a staging stays as it is, whatever becomes of its place's set."""

import pytest
from conftest import make_references, produce, shot, states
from test_staging import png, staged_project

from server.production.steps.base_step import StepError


def first_takes(pipeline, project_id, scene):
    """The takes in use of the scene's outputs, by step and what each is of."""
    return {(each.step, each.target): each.selected for each in pipeline.status(project_id, scene)
            if each.step not in ("set", "reference_image")}


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene of three shots in the town, where it's staged, and one at the inn, whose bible entry has no set."""
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    return staged_project(pipeline, project_id, kit, more=[shot("Ada comes in", characters=["ada"], location="inn")])


def nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before):
    """Everything of the scene is done as it was before, and a run of all of it asks no model for anything."""
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert first_takes(pipeline, project_id, scene) == before
    kit.calls.clear()
    job = queue.enqueue_run(project_id, scene, "run_all")
    worker.run_once()
    assert (queue.get(job.id).status, queue.get(job.id).progress, kit.calls) == ("succeeded", [], [])
    assert first_takes(pipeline, project_id, scene) == before


def test_a_set_made_later_leaves_what_was_drawn_without_one(pipeline, queue, worker, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    assert pipeline.set_of(project_id, "inn") is not None
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_a_set_turned_on_later_leaves_what_was_drawn(pipeline, queue, worker, project_id, kit, scene):
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    pipeline.generate_asset(project_id, "location", "inn", step="set")
    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": False}, step="set")
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)

    pipeline.set_asset_settings(project_id, "location", "inn", {"needed": True}, step="set")

    assert pipeline.set_of(project_id, "inn") is not None
    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_a_picture_uploaded_without_a_staging_stays(pipeline, queue, worker, project_id, kit, scene):
    produce(pipeline, project_id, scene)
    pipeline.upload(project_id, scene, "keyframe", png(64, 36, (20, 30, 40)), shot="shot_04")
    produce(pipeline, project_id, scene)
    before = first_takes(pipeline, project_id, scene)
    assert pipeline.slot(project_id, scene, "keyframe", shot="shot_04").selected_take().source == "uploaded"

    pipeline.generate_asset(project_id, "location", "inn", step="set")

    nothing_is_made_again(pipeline, queue, worker, project_id, scene, kit, before)


def test_no_shot_is_called_as_a_places_outputs_are(pipeline, project_id, kit, scene):
    """A shot with this ID would have its outputs read as those of the scene's places (Target.from_slot_key)."""
    pipeline.run(project_id, scene, "script")
    script = pipeline.script(project_id, scene)
    named = script.model_copy(update={"shots": [script.shots[0].model_copy(update={"id": "location"})]})
    with pytest.raises(StepError, match="can't have the ID 'location'"):
        pipeline.edit_script(project_id, scene, named)
