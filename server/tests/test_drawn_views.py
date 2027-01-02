"""Views of sets and stagings are kept once drawn, and only a few are drawn at a time."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from server.production.drawn_views import DrawnViews


def test_a_view_is_drawn_once_for_what_its_made_of():
    views, drawn = DrawnViews(), []

    def draw(name):
        return lambda: drawn.append(name) or name.encode()

    assert views.get(["shot", 1], draw("one")) == b"one"
    assert views.get(["shot", 1], draw("again")) == b"one"
    assert views.get(["shot", 2], draw("two")) == b"two"
    assert drawn == ["one", "two"]


def test_the_views_unused_for_longest_go_first():
    views = DrawnViews(kept_bytes=2)
    views.get("a", lambda: b"a")
    views.get("b", lambda: b"b")
    views.get("a", lambda: b"?")
    views.get("c", lambda: b"c")

    assert views.get("a", lambda: b"?") == b"a"
    assert views.get("b", lambda: b"?") == b"?"


def test_only_so_many_are_drawn_at_a_time():
    views = DrawnViews(at_once=2)
    both, lock = threading.Barrier(2, timeout=10), threading.Lock()
    now, most = 0, 0

    def draw():
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        # Each waits for another to be drawn beside it, so two are at a time; a third would be counted.
        both.wait()
        with lock:
            now -= 1
        return b"view"

    with ThreadPoolExecutor(6) as requests:
        list(requests.map(lambda number: views.get(number, draw), range(6)))

    assert most == 2


def test_a_view_that_fails_to_draw_is_drawn_again_when_next_asked_for():
    views = DrawnViews(at_once=1)

    def fail():
        raise ValueError("No picture")

    for _ in range(2):
        with pytest.raises(ValueError, match="No picture"):
            views.get("a", fail)
    assert views.get("a", lambda: b"a") == b"a"
