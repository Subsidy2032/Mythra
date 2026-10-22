from typing import get_args

import pytest

from server.db.tables import TRACK_KINDS
from server.production.models import TrackKind
from server.production.steps import tracks
from server.production.steps.base_step import Step
from server.production.steps.tracks import TrackKindInfo, track_steps


def info(kind):
    return TrackKindInfo(
        kind, kind, kind, kind.title(), "a name", "a description", default_seconds=1, example_name="",
        example_description="",
    )


def step(name, kind=None) -> type[Step]:
    return type(f"{name.title()}Step", (Step,), {"NAME": name, "TRACK": None if kind is None else info(kind)})


def test_every_track_kind_is_made_by_its_step():
    assert {kind: cls.NAME for kind, cls in track_steps().items()} == {
        "music": "music",
        "effect": "sound_effect",
        "ambience": "ambience",
    }


def test_the_database_takes_every_track_kind():
    assert TRACK_KINDS == get_args(TrackKind)


def test_two_steps_making_one_kind_are_refused(monkeypatch):
    monkeypatch.setattr(tracks, "step_classes", lambda: [step("a", "music"), step("b", "music")])
    with pytest.raises(TypeError, match="AStep and BStep both make music tracks"):
        track_steps.__wrapped__()


def test_a_kind_no_step_makes_is_refused(monkeypatch):
    monkeypatch.setattr(tracks, "step_classes", lambda: [step("script"), step("music", "music")])
    with pytest.raises(TypeError, match="No step makes effect, ambience tracks"):
        track_steps.__wrapped__()
