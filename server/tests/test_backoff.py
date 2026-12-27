"""Leaving a model alone after its provider's rate limit (server/production/backoff.py)."""

import pytest
from conftest import Clock, rate_limited

from server.clients.errors import LONGEST_WAIT, ProviderError
from server.production.backoff import Backoff

KLING = "kling/kling-4.0"


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def backoff(clock):
    return Backoff(clock.monotonic)


def refused_in_a_row(backoff, clock, times) -> list[bool]:
    """Refuse one attempt after another, each as soon as the wait before it ends: whether each waits."""
    waits = []
    for _ in range(times):
        waits.append(backoff.refused(backoff.attempt(KLING), rate_limited()))
        while backoff.reason(KLING) is not None:
            clock.sleep(1)
    return waits


def next_wait(backoff) -> str:
    """What a model's targets are told once another attempt, started now, is refused."""
    backoff.refused(backoff.attempt(KLING), rate_limited())
    return backoff.reason(KLING).split(" again ")[1]


def test_a_model_is_left_alone_after_a_refusal_saying_why(backoff, clock):
    assert backoff.reason(KLING) is None

    assert backoff.refused(backoff.attempt(KLING), rate_limited(37.2))

    reason = "Waits for kling/kling-4.0: Kit takes no more requests for now, so it's asked again within 38 seconds"
    assert backoff.reason(KLING) == reason
    # Another model isn't.
    assert backoff.reason("openai/gpt-image-2.5-flare") is None
    # The reason stays the same for the whole wait, then goes.
    clock.sleep(37)
    assert backoff.reason(KLING) == reason
    clock.sleep(0.2)
    assert backoff.reason(KLING) is None


def test_waits_grow_until_its_given_up_on(backoff, clock):
    assert refused_in_a_row(backoff, clock, 6) == [True] * 5 + [False]
    assert clock.now == 10 + 20 + 40 + 80 + 160


def test_attempts_refused_together_count_once(backoff, clock):
    together = [backoff.attempt(KLING) for _ in range(10)]
    assert all(backoff.refused(attempt, rate_limited()) for attempt in together)
    clock.sleep(10)

    assert backoff.reason(KLING) is None
    assert next_wait(backoff) == "within 20 seconds"


def test_the_longest_wait_of_those_refused_together_holds(backoff, clock):
    first, second, third = (backoff.attempt(KLING) for _ in range(3))
    backoff.refused(first, rate_limited())
    backoff.refused(second, rate_limited(60))
    backoff.refused(third, rate_limited(20))

    clock.sleep(59)
    reason = backoff.reason(KLING)
    assert reason is not None and reason.endswith("within 60 seconds")


def test_several_refusals_of_one_attempt_count_once_and_the_longest_wait_holds(backoff, clock):
    # A staged keyframe asks for several layers at once.
    attempt = backoff.attempt(KLING)
    assert all(backoff.refused(attempt, rate_limited(seconds)) for seconds in (None, 60, 20))

    clock.sleep(59)
    reason = backoff.reason(KLING)
    assert reason is not None and reason.endswith("within 60 seconds")
    clock.sleep(1)
    assert backoff.reason(KLING) is None
    assert next_wait(backoff) == "within 20 seconds"


def test_one_made_starts_the_count_over_and_leaves_a_wait_under_way(backoff, clock):
    refused_in_a_row(backoff, clock, 3)
    made, refused = backoff.attempt(KLING), backoff.attempt(KLING)
    backoff.refused(refused, rate_limited())
    backoff.made(made)

    clock.sleep(79)
    assert backoff.reason(KLING) is not None
    clock.sleep(1)
    assert backoff.reason(KLING) is None
    assert next_wait(backoff) == "within 10 seconds"


def test_a_model_that_lets_some_through_isnt_given_up_on(backoff, clock):
    # Each time, one of those started together is made before the others are refused.
    for _ in range(20):
        made, *refused = (backoff.attempt(KLING) for _ in range(5))
        backoff.made(made)
        assert all(backoff.refused(attempt, rate_limited()) for attempt in refused)
        clock.sleep(10)
        assert backoff.reason(KLING) is None


def test_refusals_of_attempts_that_each_made_something_dont_add_up(backoff, clock):
    for _ in range(20):
        assert backoff.refused(backoff.attempt(KLING), rate_limited(), True)
        reason = backoff.reason(KLING)
        assert reason is not None and reason.endswith("within 10 seconds")
        clock.sleep(10)
        assert backoff.reason(KLING) is None
    # Each still counts as the first in a row for those after it.
    assert next_wait(backoff) == "within 20 seconds"


def test_an_attempt_that_made_something_doesnt_carry_on_refusals_forgotten_meanwhile(backoff, clock):
    assert refused_in_a_row(backoff, clock, 5) == [True] * 5
    attempt = backoff.attempt(KLING)
    clock.sleep(LONGEST_WAIT + 1)

    assert backoff.refused(attempt, rate_limited(), True)
    reason = backoff.reason(KLING)
    assert reason is not None and reason.endswith("within 10 seconds")


def test_refusals_are_forgotten_a_while_after_the_last_wait(backoff, clock):
    refused_in_a_row(backoff, clock, 5)
    clock.sleep(LONGEST_WAIT - 1)
    assert not backoff.refused(backoff.attempt(KLING), rate_limited())
    clock.sleep(1)
    assert next_wait(backoff) == "within 10 seconds"


def test_refusals_that_take_long_to_come_still_add_up(backoff, clock):
    # A request can be held for minutes before it's refused, longer than refusals are remembered.
    waits = []
    for _ in range(6):
        attempt = backoff.attempt(KLING)
        clock.sleep(LONGEST_WAIT + 1)
        waits.append(backoff.refused(attempt, rate_limited()))
        while backoff.reason(KLING) is not None:
            clock.sleep(1)
    assert waits == [True] * 5 + [False]


def test_a_wait_too_long_isnt_begun(backoff):
    assert not backoff.refused(backoff.attempt(KLING), rate_limited(LONGEST_WAIT + 1))
    assert backoff.reason(KLING) is None


def test_an_error_that_isnt_a_rate_limit_isnt_waited_for(backoff):
    assert not backoff.refused(backoff.attempt(KLING), ProviderError("busy", "HTTP 503"))
