"""Using one of the project's own tracks as a step's output, as it is: a scene's music or ambience, or a sound effect.

Each kind of track belongs to the step that makes it, which describes the kind in its TRACK. Fitting a track to
where it plays (trimming or looping it to the scene's length) is left to assembly.
"""

from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath
from typing import get_args

from server.production.models import Track, TrackKind, required
from server.production.names import names
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.registry import step_classes


@dataclass(frozen=True)
class TrackKindInfo:
    kind: TrackKind
    # What a track of the kind is called, as in "sound effect".
    name: str
    # The name in a sentence, with its article if it takes one, as in "uses it as a sound effect".
    phrase: str
    # Heads the project's tracks of the kind in the script prompt.
    heading: str
    # What a suggestion asks the text model for: the track's name, and its description.
    name_ask: str
    description_ask: str
    # How long a new track's generated audio is until the user changes it, in seconds.
    default_seconds: float
    # A track of the kind a project could have, shown in a form's empty fields.
    example_name: str
    example_description: str


@cache
def track_steps() -> dict[TrackKind, type[Step]]:
    """The step that makes each kind of track, in TrackKind's order; every kind has exactly one."""
    steps: dict[TrackKind, type[Step]] = {}
    for cls in step_classes():
        if cls.TRACK is None:
            continue
        if cls.TRACK.kind in steps:
            raise TypeError(f"{steps[cls.TRACK.kind].__name__} and {cls.__name__} both make {cls.TRACK.kind} tracks")
        steps[cls.TRACK.kind] = cls
    missing = [kind for kind in get_args(TrackKind) if kind not in steps]
    if missing:
        raise TypeError(f"No step makes {', '.join(missing)} tracks; set TRACK on the step that does")
    return {kind: steps[kind] for kind in get_args(TrackKind)}


def track_kind(kind: TrackKind) -> TrackKindInfo:
    return required(track_steps()[kind].TRACK, f"No step makes {kind} tracks")


def project_track(ctx, track_id: str, kind: TrackKind) -> Track:
    """The project's track of that kind, raising StepError if there's none."""
    track = ctx.project.track(track_id)
    if track is None:
        raise StepError(f"The script's track {track_id!r} isn't in the {names().project}")
    if track.kind != kind:
        raise StepError(
            f"The script uses track {track_id!r} as {track_kind(kind).phrase}, but it's "
            f"{track_kind(track.kind).phrase}"
        )
    return track


def track_plan(ctx, track_id: str, kind: TrackKind) -> Plan:
    """A plan that copies the track in; a replaced or edited file has a new hash, which makes the output stale."""
    track = project_track(ctx, track_id, kind)
    return Plan(params={"track": track.id, "track_hash": track.content_hash})


def copy_track(ctx, plan: Plan) -> StepOutput:
    track = ctx.project.track(plan.params["track"])
    return StepOutput(
        ctx.store.media.read(track.media_key),
        duration_seconds=track.duration_seconds,
        source="track",
        extension=PurePosixPath(track.media_key).suffix,
    )
