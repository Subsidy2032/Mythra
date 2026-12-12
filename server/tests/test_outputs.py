"""Output keys: how a take names other outputs (server/production/outputs.py)."""

import pytest

from server.production.outputs import output_key, parse_output_key
from server.production.target import Target


@pytest.mark.parametrize(("key", "scene", "step", "target"), [
    ("reference_image/character/mara", 1, "reference_image", Target.for_asset("character", "mara")),
    ("reference_image/prop/lamp/lit", None, "reference_image", Target.for_asset("prop", "lamp", "lit")),
    ("keyframe/shot_01", 2, "keyframe", Target.for_shot(2, "shot_01")),
    ("sound_effect/shot_01/effect_02", 2, "sound_effect", Target.for_effect(2, "shot_01", "effect_02")),
    ("assembly", 3, "assembly", Target.for_scene(3)),
    # Another scene's output names its scene, wherever it's read.
    ("scenes/4/keyframe/shot_01", 2, "keyframe", Target.for_shot(4, "shot_01")),
    ("scenes/4/keyframe/shot_01", None, "keyframe", Target.for_shot(4, "shot_01")),
    # The project's own output (the whole film) is in no scene, wherever it's read; the film names its scenes'.
    ("film", None, "film", Target.for_project()),
    ("film_subtitles", 2, "film_subtitles", Target.for_project()),
    ("scenes/2/assembly", None, "assembly", Target.for_scene(2)),
])
def test_a_key_names_its_step_and_target_by_the_steps_scope(key, scene, step, target):
    parsed_step, parsed_target = parse_output_key(key, scene)

    assert (parsed_step.NAME, parsed_target) == (step, target)
    assert output_key(step, target, scene) == key


@pytest.mark.parametrize(("key", "scene"), [
    ("nothing/shot_01", 1),
    ("scenes/2/film", None),
    ("film/extra", None),
    ("keyframe", 1),
    ("keyframe/shot_01/extra", 1),
    ("keyframe//", 1),
    ("reference_image/character", 1),
    ("reference_image/creature/mara", 1),
    ("scenes/two/keyframe/shot_01", 1),
    ("keyframe/shot_01", None),
])
def test_a_key_that_names_no_output_is_refused(key, scene):
    with pytest.raises(ValueError):
        parse_output_key(key, scene)
