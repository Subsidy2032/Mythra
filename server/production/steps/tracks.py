"""Using one of the project's own tracks as a step's output, as it is: a scene's music or ambience, or a sound effect.

Fitting a track to where it plays (trimming or looping it to the scene's length) is left to assembly.
"""

from pathlib import PurePosixPath

from server.production.models import Track, TrackKind
from server.production.steps.base_step import Plan, StepError, StepOutput

# How tracks of each kind are named in messages.
KIND_NAMES = {"music": "music", "effect": "a sound effect", "ambience": "ambience"}


def project_track(ctx, track_id: str, kind: TrackKind) -> Track:
    """The project's track of that kind, raising StepError if there's none."""
    track = ctx.project.track(track_id)
    if track is None:
        raise StepError(f"The script's track {track_id!r} isn't in the project")
    if track.kind != kind:
        raise StepError(
            f"The script uses track {track_id!r} as {KIND_NAMES[kind]}, but it's {KIND_NAMES[track.kind]}"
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
