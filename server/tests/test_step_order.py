import pytest

from server.production.pipeline import STEPS
from server.production.steps.base_step import Step
from server.production.steps.order import StepOrderError, order_steps


def step(name, after=None, before=None) -> type[Step]:
    """A step class that only has what ordering reads; it's never instantiated."""
    return type(f"{name.title()}Step", (Step,), {"NAME": name, "AFTER": after, "BEFORE": before})


def names(classes):
    return [cls.NAME for cls in classes]


def test_pipeline_finds_every_step_in_order():
    assert [step.NAME for step in STEPS] == [
        "script",
        "reference_image",
        "voice",
        "keyframe",
        "video",
        "lipsync",
        "sound_effect",
        "ambience",
        "music",
        "subtitles",
        "assembly",
    ]


def test_a_new_step_goes_between_its_neighbours_without_changing_them():
    first, last = step("first"), step("last", after="first")
    middle = step("middle", after="first", before="last")
    assert names(order_steps([last, middle, first])) == ["first", "middle", "last"]


def test_before_alone_places_a_step():
    assert names(order_steps([step("b"), step("a", before="b")])) == ["a", "b"]


@pytest.mark.parametrize("missing", ["AFTER", "BEFORE"])
def test_steps_must_set_after_and_before(missing):
    incomplete = step("b", after="a")
    delattr(incomplete, missing)
    with pytest.raises(StepOrderError, match=f"BStep must set {missing}"):
        order_steps([step("a"), incomplete])


def test_neighbours_must_be_steps():
    with pytest.raises(StepOrderError, match="BStep is ordered next to 'c', which isn't a step"):
        order_steps([step("a"), step("b", after="a", before="c")])


def test_names_must_be_unique():
    with pytest.raises(StepOrderError, match="both named 'a'"):
        order_steps([step("a"), step("a")])


def test_cycles_are_refused():
    with pytest.raises(StepOrderError, match="Steps a, b can't be ordered"):
        order_steps([step("a", after="b"), step("b", after="a")])


def test_two_steps_in_the_same_place_are_refused():
    with pytest.raises(StepOrderError, match="Steps b, c could each come after 'a'"):
        order_steps([step("a"), step("b", after="a"), step("c", after="a")])


def test_two_first_steps_are_refused():
    with pytest.raises(StepOrderError, match="Steps a, b could each come first"):
        order_steps([step("a"), step("b")])
