"""The order of a project's scenes, which a person can change (Pipeline.move_scene). What must never happen comes
first: a move that puts anything of a scene out of date, to be paid for again; a scene lost from the order or in it
twice; and anything that still goes by the order there was."""

import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import produce, script_dict
from sqlalchemy import event, select, text
from test_film import film_states, inputs, made_scene, make_film
from test_routes import PROJECT_ROUTES, REST_OF_PATH

import server
from server.constants.ai_platforms import ModelType
from server.db.tables import SceneRow
from server.production.captions import read_webvtt
from server.production.models import Edge
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.steps import film_step
from server.production.store import SceneNotFoundError
from server.production.target import Action, Target

# How long a thread waits for another to do its part before the test fails.
WAIT_SECONDS = 10


def planned(pipeline, project_id, count) -> list[int]:
    """Scenes with nothing made in them, which are numbered from 1."""
    return [pipeline.new_scene(project_id, f"Direction {place}") for place in range(1, count + 1)]


def written(pipeline, project_id, kit, summary) -> int:
    """A new scene with a script that says this happens in it."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(summary=summary))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


def positions(sessions, project_id) -> list[int]:
    """The places of all the project's scenes there are rows of, those in its trash too."""
    with sessions() as session:
        return sorted(session.scalars(select(SceneRow.position).where(SceneRow.project_id == project_id)))


# Nothing goes out of date


def reads(in_a_scene: bool) -> list[str]:
    """The routes that read something of a project: of one scene of it, or of the rest."""
    return [path for method, path in PROJECT_ROUTES if method == "GET" and ("{scene}" in path) == in_a_scene]


def answers(client, project_id, paths, scene=1, step="keyframe") -> dict[str, tuple[int, bytes]]:
    asked = {}
    for path in paths:
        url = path.format(project_id=project_id, **{**REST_OF_PATH, "scene": scene, "step": step})
        response = client.get(url, params={"shot": "shot_01", "scene": scene})
        asked[path] = (response.status_code, response.content)
    return asked


def test_a_move_puts_nothing_out_of_date_but_the_film(client, pipeline, project_id, kit):
    made = [made_scene(pipeline, project_id, kit, line) for line in ("Nobody came.", "He was home.", "They left.")]
    make_film(pipeline, project_id)
    # One that's only written, whose run has the rest to make.
    scenes = [*made, written(pipeline, project_id, kit, "Dusk.")]

    def answered() -> dict[tuple[int, str], tuple[int, bytes]]:
        # Every answer about every scene, but for the place by which its words name it ("scene 4, Shot 1").
        return {
            (scene, path): (status, re.sub(rb"(?i)\bscene \d+", b"scene", content))
            for scene in scenes
            for path, (status, content) in answers(client, project_id, reads(in_a_scene=True), scene).items()
        }

    before = answered()
    costs = pipeline.project_costs(project_id).scenes
    pipeline.delete_scene(project_id, scenes[3])
    assert set(film_states(pipeline, project_id).values()) == {"done"}
    pipeline.restore_scene(project_id, scenes[3])

    pipeline.move_scene(project_id, scenes[3], scenes[0])
    pipeline.move_scene(project_id, scenes[2], scenes[1])

    assert pipeline.scenes(project_id) == [4, 1, 3, 2]
    after = answered()
    assert [asked for asked in before if before[asked] != after[asked]] == []
    assert pipeline.project_costs(project_id).scenes == costs
    # So a run of a finished scene has nothing to pay for.
    calls = len(kit.calls)
    for scene in made:
        pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls

    pipeline.delete_scene(project_id, scenes[3])
    assert set(film_states(pipeline, project_id).values()) == {"stale"}
    # Moved back, the film is the one that was made.
    pipeline.move_scene(project_id, scenes[2], None)
    assert set(film_states(pipeline, project_id).values()) == {"done"}


# Every scene is in the order, once


@pytest.mark.parametrize(("moved", "before", "expected"), [
    (4, 1, [4, 1, 2, 3]),
    (1, None, [2, 3, 4, 1]),
    (2, 4, [1, 3, 2, 4]),
    (1, 3, [2, 1, 3, 4]),
    (3, 4, [1, 2, 3, 4]),
    (4, None, [1, 2, 3, 4]),
])
def test_a_move_puts_a_scene_where_its_told(pipeline, project_id, moved, before, expected):
    planned(pipeline, project_id, 4)

    pipeline.move_scene(project_id, moved, before)

    assert pipeline.scenes(project_id) == expected
    # A new scene comes after them all, whatever their numbers.
    assert pipeline.new_scene(project_id) == 5
    assert pipeline.scenes(project_id) == [*expected, 5]


@pytest.mark.parametrize(("before", "expected"), [
    (1, [5, 1, 2, 3]),
    (3, [1, 2, 5, 3]),
    (None, [1, 2, 3, 5]),
])
def test_a_new_scene_is_added_where_its_told(pipeline, db_sessions, project_id, before, expected):
    planned(pipeline, project_id, 4)
    # The trash's keeps its place, and the new one's number isn't its.
    pipeline.delete_scene(project_id, 4)

    assert pipeline.new_scene(project_id, "Rain", 20, before=before) == 5

    assert pipeline.scenes(project_id) == expected
    added = pipeline.load_scene(project_id, 5)
    assert (added.direction, added.target_seconds) == ("Rain", 20)
    pipeline.restore_scene(project_id, 4)
    assert positions(db_sessions, project_id) == [1, 2, 3, 4, 5]


def test_a_new_scene_before_one_that_isnt_there_isnt_added(pipeline, project_id):
    planned(pipeline, project_id, 3)
    pipeline.delete_scene(project_id, 2)

    # One in the trash, one that never was, and the number the new one would have.
    for before in (2, 9, 4):
        with pytest.raises(SceneNotFoundError, match=r"^The scene it was to go before isn't there any more$"):
            pipeline.new_scene(project_id, before=before)

    assert pipeline.scenes(project_id) == [1, 3]
    pipeline.restore_scene(project_id, 2)
    assert pipeline.scenes(project_id) == [1, 2, 3]
    assert pipeline.new_scene(project_id) == 4


def test_a_new_scene_between_two_puts_nothing_of_theirs_out_of_date(pipeline, project_id, kit):
    first = made_scene(pipeline, project_id, kit)
    second = made_scene(pipeline, project_id, kit, line="He was home.")
    make_film(pipeline, project_id)
    before = {scene: pipeline.status(project_id, scene) for scene in (first, second)}

    added = pipeline.new_scene(project_id, before=second)

    after = {scene: pipeline.status(project_id, scene) for scene in (first, second)}
    assert [status.state for scene in after for status in after[scene]] == [
        status.state for scene in before for status in before[scene]]
    calls = len(kit.calls)
    for scene in (first, second):
        pipeline.run_all(project_id, scene)
    assert len(kit.calls) == calls
    # Its own script goes on from the first alone.
    pipeline.run(project_id, added, "script")
    assert "Story so far:\nScene 1: The hero arrives in town.\n\n" in kit.calls_of(ModelType.TEXT)[-1]
    # And the film waits for it, between them.
    assert set(film_states(pipeline, project_id).values()) == {"stale"}
    assert pipeline.film(project_id)[0].message == "Scene 2 isn't put together yet"


def test_a_restored_scene_has_the_place_it_had_among_the_others(pipeline, db_sessions, project_id):
    planned(pipeline, project_id, 4)
    pipeline.delete_scene(project_id, 2)
    pipeline.delete_scene(project_id, 4)

    pipeline.move_scene(project_id, 3, 1)
    # The end is after the trash's too, which is where the person sees it.
    pipeline.move_scene(project_id, 1, None)
    assert pipeline.scenes(project_id) == [3, 1]
    assert pipeline.new_scene(project_id) == 5

    pipeline.restore_scene(project_id, 2)
    pipeline.restore_scene(project_id, 4)
    assert pipeline.scenes(project_id) == [3, 2, 4, 1, 5]
    assert positions(db_sessions, project_id) == [1, 2, 3, 4, 5]


def test_a_new_scene_comes_after_the_trashs_too(pipeline, db_sessions, project_id):
    planned(pipeline, project_id, 2)
    pipeline.delete_scene(project_id, 2)
    pipeline.new_scene(project_id)
    pipeline.restore_scene(project_id, 2)

    assert pipeline.scenes(project_id) == [1, 2, 3]
    assert positions(db_sessions, project_id) == [1, 2, 3]


def test_a_move_that_cant_be_made_changes_nothing(pipeline, project_id):
    planned(pipeline, project_id, 4)
    pipeline.delete_scene(project_id, 2)
    gone = "^The scene it was to go before isn't there any more$"

    for before in (2, 9):
        with pytest.raises(SceneNotFoundError, match=gone):
            pipeline.move_scene(project_id, 4, before)
    for moved in (2, 9):
        with pytest.raises(SceneNotFoundError, match=f"^Project '{project_id}' has no scene {moved}$"):
            pipeline.move_scene(project_id, moved, 1)
    with pytest.raises(ValueError, match=r"^A scene can't go before itself$"):
        pipeline.move_scene(project_id, 4, 4)

    pipeline.restore_scene(project_id, 2)
    assert pipeline.scenes(project_id) == [1, 2, 3, 4]


def test_an_edit_loaded_before_a_move_leaves_the_scene_where_it_went(pipeline, store, project_id):
    planned(pipeline, project_id, 3)
    loaded = store.load_scene(project_id, 3)
    pipeline.move_scene(project_id, 3, 1)

    # A run of the scene saves it like this too, from the copy it began with.
    loaded.direction = "Rain"
    store.save_scene(project_id, loaded)

    assert pipeline.scenes(project_id) == [3, 1, 2]
    assert pipeline.load_scene(project_id, 3).direction == "Rain"


class AtOnce:
    """Two changes of one project at the same moment: the second starts when the first is about to be committed, and
    the first is committed once the second waits for it, or is done."""

    def __init__(self, sessions) -> None:
        self.sessions = sessions
        self._first: threading.Thread | None = None
        self._ready, self._go = threading.Event(), threading.Event()

    def _hold(self, session) -> None:
        if threading.current_thread() is self._first:
            self._first = None
            session.flush()
            self._ready.set()
            assert self._go.wait(WAIT_SECONDS), "The second change never came"

    def _begin(self, change: Callable[[], object]) -> None:
        self._first = threading.current_thread()
        change()

    def _waits(self) -> bool:
        """Whether a session of this database waits for another's lock."""
        waiting = "FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
        with self.sessions() as session:
            return bool(session.scalar(text(f"SELECT count(*) {waiting}")))

    def run(self, first: Callable[[], object], second: Callable[[], object]) -> None:
        with ThreadPoolExecutor(2) as pool:
            begun = pool.submit(self._begin, first)
            try:
                assert self._ready.wait(WAIT_SECONDS), "The first change was never made"
                other = pool.submit(second)
                deadline = time.monotonic() + WAIT_SECONDS
                while not other.done() and not self._waits():
                    assert time.monotonic() < deadline, "The second change neither waits nor is done"
                    time.sleep(0.01)
            finally:
                self._go.set()
            begun.result(WAIT_SECONDS)
            other.result(WAIT_SECONDS)


@pytest.fixture
def at_once(live_sessions) -> Iterator[AtOnce]:
    changes = AtOnce(live_sessions)
    event.listen(live_sessions, "before_commit", changes._hold)
    yield changes
    event.remove(live_sessions, "before_commit", changes._hold)


@pytest.mark.parametrize(("beside", "expected"), [
    ("move", [5, 1, 4, 2]),
    ("add", [5, 1, 2, 4, 6]),
    ("add between", [5, 1, 2, 6, 4]),
    ("delete", [5, 1, 2]),
    ("restore", [5, 1, 2, 3, 4]),
    ("delete for good", [5, 1, 2, 4]),
])
@pytest.mark.parametrize("move_first", [True, False])
def test_no_scene_is_lost_or_doubled_by_another_change_at_once(
    live_pipeline, live_project, live_sessions, at_once, beside, expected, move_first
):
    planned(live_pipeline, live_project, 5)
    # Between scenes 2 and 4.
    live_pipeline.delete_scene(live_project, 3)
    others = {
        "move": lambda: live_pipeline.move_scene(live_project, 4, 2),
        "add": lambda: live_pipeline.new_scene(live_project),
        "add between": lambda: live_pipeline.new_scene(live_project, before=4),
        "delete": lambda: live_pipeline.delete_scene(live_project, 4),
        "restore": lambda: live_pipeline.restore_scene(live_project, 3),
        "delete for good": lambda: live_pipeline.delete_scene_for_good(live_project, 3),
    }
    changes = [lambda: live_pipeline.move_scene(live_project, 5, 1), others[beside]]

    at_once.run(*(changes if move_first else reversed(changes)))

    assert live_pipeline.scenes(live_project) == expected
    # No two have one place, which would leave their order to their numbers.
    places = positions(live_sessions, live_project)
    assert len(set(places)) == len(places)


# Everything goes by the order there is


def _scenes(outputs) -> list[int]:
    return list(dict.fromkeys(output["target"]["scene"] for output in outputs))


# Where each route that reads a project, and not one scene of it, says its scenes in order; None for one that doesn't.
SAID_IN_ORDER: dict[str, Callable | None] = {
    "/scenes": lambda found: [scene["number"] for scene in found],
    "/numbering": lambda found: [scene["number"] for scene in found],
    "/costs": lambda found: [scene["number"] for scene in found["scenes"]],
    "/script-uses": lambda found: found[0]["scenes"],
    "/film": lambda found: _scenes(found[1]["waits_for"]),
    "/assets/{kind}/{asset_id}/dependents": _scenes,
    **dict.fromkeys((
        "", "/models", "/workflow", "/jobs", "/trash/scenes",
        "/assets", "/assets/{kind}/{asset_id}", "/assets/{kind}/{asset_id}/file", "/assets/{kind}/{asset_id}/costs",
        "/assets/{kind}/{asset_id}/change-references",
        "/locations/{location_id}/set", "/locations/{location_id}/set/view",
        "/slots/{step}", "/slots/{step}/costs", "/slots/{step}/file",
        "/tracks/{track_id}/file", "/graphics/{graphic_id}/file",
        "/characters/{character_id}/voice-sample/file", "/narrator/voice-sample/file",
    )),
}


def test_every_answer_follows_the_order(client, pipeline, queue, project_id, kit):
    under = "/projects/{project_id}"
    paths = reads(in_a_scene=False)
    assert {path.removeprefix(under) for path in paths} == set(SAID_IN_ORDER), "Say in SAID_IN_ORDER what it does"
    for scene in (1, 2, 3):
        # Its characters are seen, so the reference images are what its keyframes are made from.
        assert pipeline.new_scene(project_id) == scene
        produce(pipeline, project_id, scene)
        # The film waits for each of them to be put together with its new ending.
        pipeline.set_edges(project_id, scene, Edge(), Edge(fade_seconds=0.5))
        queue.finish(queue.enqueue_run(project_id, scene, "run_all").id, "succeeded")

    def asked() -> dict[str, tuple[int, bytes]]:
        # The assets' and the film's, each asked for a step of its own.
        assets = answers(client, project_id, [path for path in paths if "/assets" in path], step="reference_image")
        return answers(client, project_id, paths, step="film") | assets

    before = asked()
    pipeline.move_scene(project_id, 3, 1)
    after = asked()

    for path in paths:
        said = SAID_IN_ORDER[path.removeprefix(under)]
        if said is None:
            assert after[path] == before[path], path
        else:
            assert said(json.loads(before[path][1])) == [1, 2, 3], path
            assert said(json.loads(after[path][1])) == [3, 1, 2], path


def test_scenes_are_put_in_order_in_one_place():
    # By STORY_ORDER, in the store. A number says which scene it is, not where it comes.
    ordered = re.compile(r"order_by\(.*SceneRow\.number|(scene\.|scene_)?number [<>]=? .*scene(_|\.)number"
                         r"|scene(_|\.)number [<>]")
    code = Path(server.__file__).parent
    found = [
        (str(file.relative_to(code)), line.strip())
        for file in sorted(code.rglob("*.py"))
        if not {"tests", "migrations"} & set(file.parts)
        for line in file.read_text().splitlines()
        if ordered.search(line)
    ]
    # The trash is told the last deleted first; the number settles a tie.
    assert [file for file, _ in found] == ["production/trash.py"], found


def test_a_script_goes_on_from_the_scenes_now_before_it(pipeline, project_id, kit):
    dawn, noon, dusk = (written(pipeline, project_id, kit, summary) for summary in ("Dawn.", "Noon.", "Dusk."))

    def told(scene, write=lambda scene: pipeline.redo(project_id, scene, "script")) -> list[str]:
        """The story so far, as the script's prompt has it when it's written again."""
        write(scene)
        story = kit.calls_of(ModelType.TEXT)[-1].split("Story so far:\n")[1].split("\n\n")[0]
        return story.splitlines()

    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(summary="Dusk."))
    pipeline.move_scene(project_id, dusk, noon)
    assert told(dusk) == ["Scene 1: Dawn."]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(summary="Noon."))
    assert told(noon) == ["Scene 1: Dawn.", "Scene 2: Dusk."]
    # A change of a script is told the same.
    shots = [shot.assigned_id for shot in pipeline.script(project_id, noon).shots]

    def change(scene):
        take = pipeline.slot(project_id, scene, "script").selected
        action = Action("script", Target.for_scene(scene))
        # What it's told is what matters: the reply is a whole script, which isn't one to a change.
        with pytest.raises(StepFailedError):
            pipeline.change_take(project_id, scene, action, take=take, change="More rain", shots=shots)

    assert told(noon, change) == ["Scene 1: Dawn.", "Scene 2: Dusk."]

    pipeline.move_scene(project_id, noon, dawn)
    assert told(noon) == ["This is the first scene."]


def test_the_film_follows_the_order(pipeline, project_id, kit):
    first = made_scene(pipeline, project_id, kit)
    second = made_scene(pipeline, project_id, kit, line="He was home.")
    make_film(pipeline, project_id)
    pipeline.move_scene(project_id, second, first)
    assert film_states(pipeline, project_id) == {"film_subtitles": "stale", "film": "stale"}
    calls = len(kit.calls)

    make_film(pipeline, project_id)

    assert len(kit.calls) == calls
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}
    assert inputs(pipeline, project_id, "film") == ["scenes/2/assembly", "scenes/1/assembly", "film_subtitles"]
    cues = read_webvtt(pipeline.read_take(project_id, None, "film_subtitles"))
    # Each scene runs 4 s.
    assert "He was home." in cues[0].text and cues[0].start < 4
    assert "Nobody expected him back." in cues[1].text and cues[1].start >= 4


def test_a_film_being_made_as_a_scene_moves_is_out_of_date(pipeline, queue, worker, project_id, kit, monkeypatch):
    first, second = made_scene(pipeline, project_id, kit), made_scene(pipeline, project_id, kit, line="He was home.")
    join = film_step.join

    def move_then_join(*args):
        pipeline.move_scene(project_id, second, first)
        return join(*args)

    monkeypatch.setattr(film_step, "join", move_then_join)
    queue.enqueue_film(project_id)

    assert worker.run_once().status == "succeeded"

    # Its video is of the order there was, and says so.
    assert inputs(pipeline, project_id, "film")[:2] == ["scenes/1/assembly", "scenes/2/assembly"]
    assert film_states(pipeline, project_id) == {"film_subtitles": "stale", "film": "stale"}


def test_a_scene_that_moves_between_the_films_captions_and_its_video(
    pipeline, queue, worker, project_id, kit, monkeypatch
):
    first, second = made_scene(pipeline, project_id, kit), made_scene(pipeline, project_id, kit, line="He was home.")
    render = film_step.render_webvtt

    def move_then_render(cues):
        if pipeline.scenes(project_id) == [first, second]:
            pipeline.move_scene(project_id, second, first)
        return render(cues)

    monkeypatch.setattr(film_step, "render_webvtt", move_then_render)
    queue.enqueue_film(project_id)

    # The film isn't put together in one order with captions in another.
    failed = worker.run_once()
    assert failed.status == "failed"
    assert "waits on film subtitles for the whole film (out of date)" in failed.error
    queue.enqueue_film(project_id)
    assert worker.run_once().status == "succeeded"
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}
    assert inputs(pipeline, project_id, "film")[:2] == ["scenes/2/assembly", "scenes/1/assembly"]


def test_messages_name_scenes_by_their_new_places(pipeline, project_id, kit):
    made_scene(pipeline, project_id, kit)
    waiting = pipeline.new_scene(project_id)
    pipeline.move_scene(project_id, waiting, 1)

    assert pipeline.film(project_id)[0].message == "Scene 1 isn't put together yet"
    with pytest.raises(StepNotReadyError, match=r"^Put scene 1 together first$"):
        pipeline.check_film_job(project_id)
    # Which none of them is told by the number it's kept by.
    assert pipeline.film(project_id)[0].waits_for == [Action("assembly", Target.for_scene(waiting))]


# The API


def test_moving_over_the_api(client, pipeline, queue, project_id):
    planned(pipeline, project_id, 3)
    place = f"/projects/{project_id}/scenes/{{}}/place"

    assert client.put(place.format(3), json={"before": 1}).status_code == 204
    assert client.put(place.format(1), json={"before": None}).status_code == 204
    assert [scene["number"] for scene in client.get(f"/projects/{project_id}/scenes").json()] == [3, 2, 1]
    pipeline.delete_scene(project_id, 2)

    gone = {"detail": "The scene it was to go before isn't there any more"}
    for before in (2, 9):
        refused = client.put(place.format(1), json={"before": before})
        assert (refused.status_code, refused.json()) == (404, gone)
    assert client.put(place.format(2), json={"before": 1}).status_code == 404
    itself = client.put(place.format(1), json={"before": 1})
    assert (itself.status_code, itself.json()) == (400, {"detail": "A scene can't go before itself"})
    # One sent without saying where isn't one to the end.
    for body in ({}, {"before": 0}, {"before": 2**31}, {"before": 3, "after": 1}):
        assert client.put(place.format(1), json=body).status_code == 422, body
    # A script being written was told the scenes before it, so the order waits for it as every edit does.
    job = queue.enqueue_run(project_id, 1, "run", step="script")
    queue.claim("w")
    queue.start_generation(job, Action("script", Target.for_scene(1)), None, exclusive=True)
    assert client.put(place.format(1), json={"before": 3}).status_code == 409

    assert pipeline.scenes(project_id) == [3, 1]


def test_adding_a_scene_between_two_over_the_api(client, pipeline, project_id):
    planned(pipeline, project_id, 2)
    scenes = f"/projects/{project_id}/scenes"

    added = client.post(scenes, json={"direction": "Rain", "before": 2})
    assert (added.status_code, added.json()) == (201, {"number": 3})
    # Left out, it's after the last, as null is.
    assert client.post(scenes, json={}).json() == {"number": 4}
    assert client.post(scenes, json={"before": None}).json() == {"number": 5}
    assert [scene["number"] for scene in client.get(scenes).json()] == [1, 3, 2, 4, 5]

    refused = client.post(scenes, json={"before": 9})
    assert (refused.status_code, refused.json()) == (
        404, {"detail": "The scene it was to go before isn't there any more"})
    for before in (0, 2**31, "first"):
        assert client.post(scenes, json={"before": before}).status_code == 422, before
    assert len(pipeline.scenes(project_id)) == 5
