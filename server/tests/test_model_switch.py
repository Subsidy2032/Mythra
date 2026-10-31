"""Choosing another model for a step: what it made stays done unless the new model would get another request."""

import pytest
from conftest import KIT_PLATFORM, states

from server.constants.ai_platforms import Model, ModelType
from server.production.context import StepContext
from server.production.models import Take
from server.production.pipeline import STEPS_BY_NAME
from server.production.target import Target

# Takes the same requests as kit-image: as many reference images, the same aspect ratios, and a seed.
TWIN = Model(KIT_PLATFORM, "kit-image-twin", ModelType.IMAGE, max_reference_images=4, aspect_ratios=("16:9", "1:1"),
             supports_seed=True)
# Makes only 16:9 images, so a character reference is asked for in 16:9 rather than square.
WIDE = Model(KIT_PLATFORM, "kit-image-wide", ModelType.IMAGE, max_reference_images=4, aspect_ratios=("16:9",),
             supports_seed=True)
HERO = Target.for_asset("character", "hero")


@pytest.fixture
def scene(pipeline, project_id, store):
    """A scripted scene with its reference images made, and the other image models in the catalog."""
    store.add_model(TWIN)
    store.add_model(WIDE)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    for kind, asset_id in (("character", "hero"), ("location", "town")):
        pipeline.generate_asset(project_id, kind, asset_id)
    return scene


def hero_take(ctx: StepContext) -> Take:
    take = ctx.slot("reference_image", HERO).selected_take()
    assert take is not None
    return take


def use_model(pipeline, project_id, model, *steps):
    for step in steps:
        pipeline.set_model(project_id, step, model.platform, model.id)


def test_outputs_stay_done_when_the_new_model_gets_the_same_request(pipeline, project_id, scene):
    pipeline.run(project_id, scene, "keyframe")

    use_model(pipeline, project_id, TWIN, "reference_image", "keyframe")

    assert set(states(pipeline, project_id, scene, "keyframe").values()) == {"done"}
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"
    # The next take is the new model's, and each take says which model made it.
    pipeline.redo(project_id, scene, "keyframe", "shot_01")
    takes = pipeline.slot(project_id, scene, "keyframe", shot="shot_01").takes
    assert [take.model for take in takes] == ["kit/kit-image", "kit/kit-image-twin"]


def test_outputs_go_stale_when_the_new_model_changes_the_request(pipeline, project_id, scene):
    use_model(pipeline, project_id, WIDE, "reference_image")
    assert pipeline.asset_status(project_id, "character", "hero").state == "stale"
    # A location is asked for in the project's 16:9 either way.
    assert pipeline.asset_status(project_id, "location", "town").state == "done"

    pipeline.run(project_id, scene, "voice")
    pipeline.generate_asset(project_id, "character", "hero")
    pipeline.run(project_id, scene, "keyframe")
    pipeline.run(project_id, scene, "video")
    # The basic video model makes only 10-second clips, without references or a first frame.
    pipeline.set_model(project_id, "video", KIT_PLATFORM, "kit-video-basic")
    assert set(states(pipeline, project_id, scene, "video").values()) == {"stale"}


def test_takes_hashed_with_their_model_stay_done_until_the_request_changes(pipeline, project_id, scene, store):
    """Takes made before the model was left out of the hash recorded it in theirs."""
    ctx = StepContext(store, store.load_project(project_id))
    plan = ctx.plan(STEPS_BY_NAME["reference_image"], HERO)
    hero_take(ctx).input_hash = ctx.old_plan_hash(plan, "kit/kit-image")
    store.save_project(ctx.project)
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"

    use_model(pipeline, project_id, TWIN, "reference_image")
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"

    use_model(pipeline, project_id, WIDE, "reference_image")
    assert pipeline.asset_status(project_id, "character", "hero").state == "stale"


def test_an_old_hash_counts_whichever_model_of_the_type_made_it(pipeline, project_id, scene, store):
    ctx = StepContext(store, store.load_project(project_id))
    plan = ctx.plan(STEPS_BY_NAME["reference_image"], HERO)
    take = hero_take(ctx)

    # Made by the twin, while the project uses kit-image.
    take.input_hash = ctx.old_plan_hash(plan, "kit/kit-image-twin")
    store.save_project(ctx.project)
    assert pipeline.asset_status(project_id, "character", "hero").state == "done"

    # A model of another type never made it.
    ctx = StepContext(store, store.load_project(project_id))
    hero_take(ctx).input_hash = ctx.old_plan_hash(plan, "kit/kit-video")
    store.save_project(ctx.project)
    assert pipeline.asset_status(project_id, "character", "hero").state == "stale"


def test_accepting_an_old_take_gives_it_the_new_hash(pipeline, project_id, scene, store):
    ctx = StepContext(store, store.load_project(project_id))
    plan = ctx.plan(STEPS_BY_NAME["reference_image"], HERO)
    hero_take(ctx).input_hash = ctx.old_plan_hash(plan, "kit/kit-image")
    store.save_project(ctx.project)

    pipeline.accept_asset(project_id, "character", "hero")

    take = pipeline.asset_slot(project_id, "character", "hero").selected_take()
    assert take is not None and take.input_hash == ctx.plan_hash(plan)
