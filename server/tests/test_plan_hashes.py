"""Every output's plan hash for a scene made with everything a film uses, pinned as existing projects' takes recorded
them: a change to how steps plan that would put those takes out of date fails here first.

If a plan is meant to change, add what it was before to the step's older_plans (Step.older_plans), so takes made from
it still count as made from the new one; PINNED stays as it is. Update it only for a change meant to put such takes out
of date.
"""

import dataclasses
import json

import pytest
from conftest import produce, script_dict, shot, wav
from test_end_cards import half_logo
from test_staging import staged_project

from server.constants.ai_platforms import ModelType
from server.production.models import Cut, Editing, EffectEdit, EndCard, ShotEdit
from server.production.pipeline import STEPS_BY_NAME
from server.production.target import Target


def effect(description, start, duration, track=None):
    return {"description": description, "start_seconds": start, "duration_seconds": duration, "track": track}


SCRIPT = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="It never stops.", first_frame="Rain on stones",
             sounds=[effect("Thunder", 0.5, 2.0), effect("", 2.0, 1.0, track="whisper")]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", line_start_seconds=0.5, sounds=[effect("Footsteps on stone", 1.0, 1.5)]),
        shot("An empty street", location="town", seconds=4),
    ],
    music_needed=True,
    ambience="Heavy rain on a stone square",
)

PINNED = {
    "script": "aa8ff82fd67f451b3db15b403034650d9367f096ef222bbc454e42e962ce02de",
    "reference_image/location/town": "f3ca3e7e0a29fd30e571b97f18ab20d2f4685684c2467338bb49370bce47b738",
    "reference_image/character/hero": "4a7f8fb3dd668ff65d00d8ba5a99cf028191630d6f040898b6905d4e67a15972",
    "voice/shot_01": "7515995ddd4691fb98db31084741d8c12d3272498c2703a5450dd0b15e9a5919",
    "voice/shot_02": "3872a56c7121ac369daeeebff60a6ae3628d2dc182b4c93c1adb4e368c1be992",
    "voice/shot_03": "757bf16d4feabc89295c4b5d86676807c19a321806279a2dba56dc9d32ba985c",
    "keyframe/shot_01": "7949e09773d42ac933a28ddeb53c6eadf016db6037b979015167b024ff43a3ce",
    "keyframe/shot_02": "4dd3dd0d204f4c913a79270207e31eb4c8581d46354543fd53ad3c78cf5e629c",
    "keyframe/shot_03": "6a2deaf3ddb42a21413117259f12af767a7b8be80aa121d4085cc62743561cd1",
    "video/shot_01": "94f2bb2610ba94975c350705b6e7a8f854492b932084a592af2ce7f0c5c2a860",
    "video/shot_02": "b19606c0c3f6e3e3509ecb98e083e8a6f5e8bc149d6a1fd47621afbe6a5f88e2",
    "video/shot_03": "b61ec9df0a34a011976e3ea867f968c5ee56eb2e17613923bf5b99f46b33ad58",
    "lipsync/shot_01": "757bf16d4feabc89295c4b5d86676807c19a321806279a2dba56dc9d32ba985c",
    "lipsync/shot_02": "4ef72db6045ef686f05eb2226f1617181870c7c73f9982bf0e1beeef552fe94b",
    "lipsync/shot_03": "757bf16d4feabc89295c4b5d86676807c19a321806279a2dba56dc9d32ba985c",
    "sound_effect/shot_01/sfx_01": "c0b7a7f849f30388a364f82d2144a4a8e943fa90e66151332c3c04eda1f713b2",
    "sound_effect/shot_01/sfx_02": "dff023b4659575beaadb721615f6e451980011e5fda213587088806f39284623",
    "sound_effect/shot_02/sfx_03": "39abc4a16a6e925382e0b50c02e53af5696751b7facbefa9ee7207293aa74f51",
    "ambience": "91bb7b5748416490acc5bae529b70628b579e3b2f62af730afa55cd4d01ffccb",
    "music": "275abb28a9d03ccfc0142708a16864acfc41b968bbe2d2adc78870345685ac4c",
    "subtitles": "c8799ab1154765312c3075bcfabff12e4870eb5075a193139add99790c779092",
    "assembly": "fe623e29204a3cfe1b70ed1868324e14fbc1405f1ddd7e71567e3550e209ba96",
}

# The same for a scene staged in 3D (test_staging.staged_project). Its keyframes' plans are pinned without their files:
# the plate is one, a PNG whose bytes depend on the image library.
STAGED_PINNED = {
    "staging/location/town": "17daad82a537975bf9922e1fe4be462638f6d98de33c064795d206e19dfe8691",
    "plate/shot_01": "e936bd6317d63a11eedbbd942c943d3173161fb51e62a3b7b7af438b0995f5a7",
    "plate/shot_02": "fec45c25b4f73b73e8d898f3cef704b8af66f4b686dc26a2209b76c038d3b4e4",
    "plate/shot_03": "5e2f77cf834641bc384c907d1bae94e344850ffd182e51ec3a163e34efbaf5fa",
    "keyframe/shot_01": "59da3c522b4890a9c313d6b7f62786dd1990839a09a0f320ba347a0338edfe18",
    "keyframe/shot_02": "d3426ccf5d37cd63aa450f046945283f99c082aeaa92dbf53dd419503c90bbad",
    "keyframe/shot_03": "da1539c2529d4367f50a06da0215f80b441370c7b3e16a7353070620eb93bc5b",
}

# The same for a staged scene with a shot at a place without a set, which is drawn as without staging, and with the
# clips. No plan has its pictures (PNG files) here, only the set.
TWO_PLACES_PINNED = {
    "staging/location/town": "17daad82a537975bf9922e1fe4be462638f6d98de33c064795d206e19dfe8691",
    "plate/shot_01": "e936bd6317d63a11eedbbd942c943d3173161fb51e62a3b7b7af438b0995f5a7",
    "plate/shot_02": "fec45c25b4f73b73e8d898f3cef704b8af66f4b686dc26a2209b76c038d3b4e4",
    "plate/shot_03": "5e2f77cf834641bc384c907d1bae94e344850ffd182e51ec3a163e34efbaf5fa",
    "keyframe/shot_01": "235aa3016a6e4ebbc60a64b8586a31af2a39006c98eb14a974abd7377444d4f3",
    "keyframe/shot_02": "88e45c80725e36ff2fd4f7aecfa92b462db7f11bee822ce29f435f88f75dff2a",
    "keyframe/shot_03": "d589e6c576e88c701df8279015dad433ab8eeb35b79481d8b6827b855d5bea1b",
    "keyframe/shot_04": "fc192f8e96a063ccb45a0ba0934596d6d8f7e7316b1955891133baf195b24b7c",
    "video/shot_01": "c63ea69b8886420e4215c10796718ca010109c03883b52d42c2e2b3665a52e84",
    "video/shot_02": "349a568e8648ce2d8112162f7f0eb26e92a3c12016bd2b123a535fe3f5c5d794",
    "video/shot_03": "df47d8ddcadfab9dc7b7dbc8c60d1874f03486fd6578350769c34096636bcb62",
    "video/shot_04": "2c6b642d488a2eccc5e2d53554fea1ac96f40fc92b284d901dd43abdc38126c0",
}


@pytest.fixture
def scene(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Whisper", wav(1.5), description="A dry rasping whisper", kind="effect",
                       track_id="whisper")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCRIPT)
    number = pipeline.new_scene(project_id)
    produce(pipeline, project_id, number, marked=True)
    pipeline.add_graphic(project_id, "Logo", half_logo(), graphic_id="logo")
    video_take = pipeline.slot(project_id, number, "video", shot="shot_01").selected
    pipeline.edit_scene(project_id, number, Editing(
        cuts={"shot_02": Cut(kind="dissolve", seconds=0.5)},
        shots={"shot_01": {video_take: ShotEdit(trim_end_seconds=0.2, line_gain_db=-2,
                                                effects={"sfx_01": EffectEdit(start_seconds=0.7, gain_db=1)})}},
        end_card=EndCard(graphic="logo", after_seconds=2),
    ))
    produce(pipeline, project_id, number)
    return number


def plans(pipeline, project_id, scene):
    """The context, and every output's step, target and plan, by its slot key: the scene's, then the reference
    images'."""
    ctx = pipeline._context(project_id, scene)
    found = {}
    statuses = pipeline.status(project_id, scene) + pipeline.references(project_id)
    for status in statuses:
        step = STEPS_BY_NAME[status.step]
        target = Target(**{**status.target.__dict__})
        found[target.slot_key(step.NAME)] = (step, target, ctx.plan(step, target))
    return ctx, found


def without_pictures(plan):
    """The plan without the pictures it sends, whose bytes depend on the image library."""
    return dataclasses.replace(plan, files={name: file for name, file in plan.files.items() if file.take.content})


def test_every_output_is_done(pipeline, project_id, scene):
    statuses = pipeline.status(project_id, scene) + pipeline.references(project_id)
    assert {status.state for status in statuses} <= {"done", "skipped"}


def test_takes_made_from_the_pinned_plans_are_made_from_todays(pipeline, project_id, scene):
    ctx, found = plans(pipeline, project_id, scene)

    assert set(found) == set(PINNED)
    assert [key for key, asked in found.items() if not ctx.made_from(*asked, PINNED[key])] == []


def test_a_plan_unlike_the_pinned_ones_would_put_their_takes_out_of_date(pipeline, project_id, scene):
    ctx, found = plans(pipeline, project_id, scene)
    step, target, plan = found["lipsync/shot_02"]

    moved = dataclasses.replace(plan, params={**plan.params, "line_start_seconds": 1.5})

    assert not ctx.made_from(step, target, moved, PINNED["lipsync/shot_02"])


def test_a_staged_scenes_plans_keep_their_hashes(pipeline, project_id, kit):
    scene = staged_project(pipeline, project_id, kit)
    produce(pipeline, project_id, scene)

    ctx, found = plans(pipeline, project_id, scene)
    pinned = {key: (step, target, dataclasses.replace(plan, files={}) if step.NAME == "keyframe" else plan)
              for key, (step, target, plan) in found.items() if key in STAGED_PINNED}

    assert set(pinned) == set(STAGED_PINNED)
    assert [key for key, asked in pinned.items() if not ctx.made_from(*asked, STAGED_PINNED[key])] == []


def test_takes_of_a_scene_at_two_places_are_made_from_todays_plans(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Inn", "A low room", location_id="inn")
    at_the_inn = shot("Ada comes in", characters=["ada"], location="inn", first_frame="Ada in the doorway")
    scene = staged_project(pipeline, project_id, kit, more=[at_the_inn])
    produce(pipeline, project_id, scene)

    ctx, found = plans(pipeline, project_id, scene)
    # The staging of the inn, which the scene isn't staged at, is only listed to say so.
    pinned = {key: (step, target, without_pictures(plan)) for key, (step, target, plan) in found.items()
              if step.NAME in ("staging", "plate", "keyframe", "video") and plan.skip_reason is None}

    assert set(pinned) == set(TWO_PLACES_PINNED)
    assert [key for key, asked in pinned.items() if not ctx.made_from(*asked, TWO_PLACES_PINNED[key])] == []
