"""Output keys: how a take names the takes of other outputs it was made from or given (TakeInput.output).

An output key is its output's slot key (Target.slot_key: "reference_image/character/mara/side_view",
"keyframe/shot_01", "staging/location/bar", "film"), read in the scene of the take that names it. An output of another
scene is named with its scene first ("scenes/2/keyframe/shot_01"), so a key always says what it points at. Whether a key
is a reference image's, the project's own or a scene output's is its step's scope, not the caller's guess. A slot's own
key, in its scene's or the project's slots, is a slot key, not an output key: it never names a scene.
"""

from server.production.steps.base_step import Step
from server.production.steps.registry import all_steps
from server.production.target import PLACE, Target

# What starts the key of an output in another scene than the take's: "scenes/2/keyframe/shot_01".
SCENE_PREFIX = "scenes"
# How many parts after the step a scene output's key has, by its step's scope.
_PARTS = {"scene": 0, "place": 2, "shot": 1, "effect": 2}


def output_key(step_name: str, target: Target, scene: int | None) -> str:
    """The key a take of scene (None for one of the project's, such as a reference image's) names an output by: its
    slot key, after the scene it's in when that's another one."""
    key = target.slot_key(step_name)
    if target.is_asset or target.is_project or target.scene == scene:
        return key
    return f"{SCENE_PREFIX}/{target.scene}/{key}"


def parse_output_key(key: str, scene: int | None) -> tuple[Step, Target]:
    """The step and target an output key names, read in a take of scene (None for one of the project's), raising
    ValueError for a key that names no output: an unknown step, the wrong number of parts for its scope, an asset kind
    that isn't one, or a scene's output in a take that's in no scene."""
    parts = key.split("/")
    if parts[0] == SCENE_PREFIX:
        if len(parts) < 3 or not parts[1].isdigit():
            raise ValueError(f"No output {key!r}")
        scene, parts = int(parts[1]), parts[2:]
    step = all_steps().get(parts[0])
    if step is None or not all(parts):
        raise ValueError(f"No output {key!r}")
    if step.SCOPE == "asset":
        if len(parts) not in (3, 4):
            raise ValueError(f"No output {key!r}")
        return step, Target.from_slot_key("/".join(parts), None)[1]
    if step.SCOPE == "project":
        # The project's own output is in no scene, so a key never names one before it.
        if len(parts) != 1 or key.startswith(f"{SCENE_PREFIX}/"):
            raise ValueError(f"No output {key!r}")
        return step, Target.for_project()
    if scene is None:
        raise ValueError(f"{key!r} is a scene's output, but names no scene")
    # A place's key and an effect's have as many parts, and only a place's first is PLACE.
    if len(parts) != _PARTS[step.SCOPE] + 1 or (step.SCOPE == "place") != (parts[1:2] == [PLACE]):
        raise ValueError(f"No output {key!r}")
    return step, Target.from_slot_key("/".join(parts), scene)[1]
