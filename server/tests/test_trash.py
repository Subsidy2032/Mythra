"""A project's trash (server/production/trash.py): a deleted scene stays in it with all that was made for it, out of
the project, until it's restored or deleted for good. What must never happen comes first: a scene of the project's, or
one just restored, deleted for good; a scene in the trash that loses its files; anything made in one; and one that
still shows where it was deleted from."""

import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import kit_project, produce, script_dict, shot
from sqlalchemy import func, select
from test_film import made_scene, make_film
from test_routes import PROJECT_ROUTES, REST_OF_PATH

import server
from server.constants.ai_platforms import ModelType
from server.db.tables import JobRow, SceneRow, SlotRow, TakeRow
from server.production import trash
from server.production.jobs import GENERATIONS_LOCK, CancelRequestedError, ProjectBusyError
from server.production.models import Slot
from server.production.store import ConcurrentEditError, ProjectNotFoundError, SceneNotFoundError
from server.production.target import Action, Target

TRASHED_SCENES = "/projects/{project_id}/trash/scenes"
# Says which scenes in the trash use something too, so that removing it is asked about.
SCRIPT_USES = "/projects/{project_id}/script-uses"
NOT_IN_TRASH = "^That scene isn't in the trash$"
SCRIPT_1, SCRIPT_2 = (Action("script", Target.for_scene(scene)) for scene in (1, 2))


def later(days: float) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


def kept(sessions, store, project_id, scene) -> tuple[list[dict], dict[str, bytes]]:
    """All there is of a scene: its rows with its outputs' and their takes', and its files."""
    with sessions() as session:
        rows = [
            session.scalars(select(SceneRow).where(SceneRow.project_id == project_id, SceneRow.number == scene)).all(),
            session.scalars(select(SlotRow).where(SlotRow.project_id == project_id, SlotRow.scene_number == scene)
                            .order_by(SlotRow.id)).all(),
            session.scalars(select(TakeRow).join(SlotRow).where(
                SlotRow.project_id == project_id, SlotRow.scene_number == scene)
                            .order_by(TakeRow.slot_id, TakeRow.number)).all(),
        ]
        values = [{column.key: getattr(row, column.key) for column in row.__table__.columns}
                  for table in rows for row in table]
    folder = store.media.path(f"{project_id}/scenes/{scene:03d}")
    files = {str(file.relative_to(folder)): file.read_bytes() for file in sorted(folder.rglob("*")) if file.is_file()}
    return values, files


def number_of(session, project_id) -> list[int]:
    """The scenes there are rows of, in the project or its trash."""
    query = select(SceneRow.number).where(SceneRow.project_id == project_id).order_by(SceneRow.number)
    return list(session.scalars(query))


@pytest.fixture
def scenes(pipeline, project_id) -> tuple[int, int]:
    """Two whole scenes."""
    made = []
    for _ in range(2):
        made.append(pipeline.new_scene(project_id))
        produce(pipeline, project_id, made[-1])
    return made[0], made[1]


# Never deleted for good while it's in its project


def test_a_scene_in_its_project_cant_be_deleted_for_good(pipeline, store, db_sessions, project_id, scenes):
    before = kept(db_sessions, store, project_id, scenes[1])
    assert before[1]

    with pytest.raises(SceneNotFoundError, match=NOT_IN_TRASH):
        pipeline.delete_scene_for_good(project_id, scenes[1])
    # Nor does the purge take one, whatever the time.
    assert pipeline.purge_trash(later(days=10_000)) == 0

    assert kept(db_sessions, store, project_id, scenes[1]) == before
    assert pipeline.scenes(project_id) == list(scenes)


def test_the_purge_takes_only_the_scenes_whose_time_is_up(pipeline, store, db_sessions, project_id, scenes):
    due, in_project = scenes
    pipeline.delete_scene(project_id, due)
    # Deleted ten days later, it has ten more.
    other = pipeline.new_scene(project_id, "Later")
    pipeline.delete_scene(project_id, other)
    with db_sessions.begin() as session:
        session.get(SceneRow, (project_id, other)).trashed_until += timedelta(days=10)
    before = {scene: kept(db_sessions, store, project_id, scene) for scene in (in_project, other)}

    assert pipeline.purge_trash() == pipeline.purge_trash(later(days=29)) == 0
    assert kept(db_sessions, store, project_id, due)[1]
    assert pipeline.purge_trash(later(days=31)) == 1

    assert kept(db_sessions, store, project_id, due) == ([], {})
    assert not store.media.path(f"{project_id}/scenes/001").exists()
    assert {scene: kept(db_sessions, store, project_id, scene) for scene in (in_project, other)} == before
    assert pipeline.purge_trash(later(days=31)) == 0


def test_a_scene_restored_as_the_purge_reaches_it_is_kept(
    pipeline, store, db_sessions, project_id, scenes, monkeypatch
):
    pipeline.delete_scene(project_id, scenes[0])
    delete_scene = trash.delete_scene
    found = []

    def restore_first(store, project_id, number, *still):
        found.append(number)
        trash.restore_scene(store, project_id, number)
        return delete_scene(store, project_id, number, *still)

    monkeypatch.setattr(trash, "delete_scene", restore_first)

    assert pipeline.purge_trash(later(days=31)) == 0

    assert found == [scenes[0]]
    rows, files = kept(db_sessions, store, project_id, scenes[0])
    assert files and rows[0]["trashed_until"] is None
    assert pipeline.scenes(project_id) == list(scenes)


def test_a_scene_given_more_time_as_the_purge_reaches_it_is_kept(
    pipeline, store, db_sessions, project_id, scenes, monkeypatch
):
    pipeline.delete_scene(project_id, scenes[0])
    delete_scene = trash.delete_scene

    def delete_again_first(store, project_id, number, *still):
        # Restored and deleted again meanwhile, it's in the trash, but until another day.
        with db_sessions.begin() as session:
            session.get(SceneRow, (project_id, number)).trashed_until += timedelta(days=30)
        return delete_scene(store, project_id, number, *still)

    monkeypatch.setattr(trash, "delete_scene", delete_again_first)

    assert pipeline.purge_trash(later(days=31)) == 0

    assert kept(db_sessions, store, project_id, scenes[0])[1]
    assert [scene.number for scene in pipeline.trashed_scenes(project_id)] == [scenes[0]]


def test_a_scene_whose_files_cant_be_deleted_keeps_no_other_from_being_purged(
    pipeline, store, db_sessions, project_id, scenes, monkeypatch, caplog
):
    left = {f"{project_id}/scenes/001/{file}" for file in kept(db_sessions, store, project_id, scenes[0])[1]}
    for scene in scenes:
        pipeline.delete_scene(project_id, scene)
    delete_folder = store.media.delete_folder

    def refuse_the_first(key):
        if key.endswith("/001"):
            raise PermissionError("not yours")
        return delete_folder(key)

    monkeypatch.setattr(store.media, "delete_folder", refuse_the_first)

    with caplog.at_level(logging.INFO, logger="server"):
        assert pipeline.purge_trash(later(days=31)) == 1

    assert kept(db_sessions, store, project_id, scenes[1]) == ([], {})
    [record] = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert (record.getMessage(), record.fields["project"], record.fields["scene"]) == (
        "purging a scene failed", project_id, 1)
    assert "not yours" in record.fields["error"]
    # Its rows are gone, so another purge doesn't find it; the sweep of orphans finds its files.
    assert pipeline.purge_trash(later(days=31)) == 0
    assert left and left <= set(store.orphaned_media(timedelta(0)))


def test_restoring_a_scene_that_was_purged_finds_none(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.delete_scene(project_id, scene)
    pipeline.purge_trash(later(days=31))

    with pytest.raises(SceneNotFoundError, match=NOT_IN_TRASH):
        pipeline.restore_scene(project_id, scene)


# Its files are kept


def test_the_orphans_sweep_leaves_a_trashed_scenes_files(pipeline, store, db_sessions, project_id, scenes):
    before = kept(db_sessions, store, project_id, scenes[0])
    pipeline.delete_scene(project_id, scenes[0])
    orphan = f"{project_id}/scenes/001/orphan.mp3"
    store.media.write(orphan, b"a take that was never saved")
    old = time.time() - 40 * 24 * 3600
    for key in store.media.keys():
        os.utime(store.media.path(key), (old, old))

    assert store.delete_orphaned_media() == [orphan]

    pipeline.restore_scene(project_id, scenes[0])
    assert kept(db_sessions, store, project_id, scenes[0]) == before


# Nothing is made in it


def test_deleting_a_scene_stops_its_jobs_and_no_others(pipeline, queue, project_id, scenes):
    first, second = scenes
    running = queue.enqueue_run(project_id, first, "run_all")
    assert queue.claim("w").id == running.id
    queued = queue.enqueue_run(project_id, first, "redo", step="voice")
    beside = [queue.enqueue_run(project_id, second, "run_all"), queue.enqueue_asset(project_id, "character", "hero")]
    finished = queue.enqueue_run(project_id, first, "redo", step="script")
    queue.finish(finished.id, "succeeded")

    pipeline.delete_scene(project_id, first)

    for restored in (False, True):
        if restored:
            # Restoring starts nothing again: nothing is paid for that no one asked for.
            pipeline.restore_scene(project_id, first)
        assert (queue.get(running.id).status, queue.get(running.id).cancel_requested) == ("running", True)
        assert queue.get(queued.id).status == "cancelled" and queue.get(queued.id).finished_at is not None
        assert queue.get(finished.id).status == "succeeded"
        assert [(queue.get(job.id).status, queue.get(job.id).cancel_requested) for job in beside] == [
            ("queued", False)] * 2
        with pytest.raises(CancelRequestedError):
            queue.start_generation(running, SCRIPT_1, None, exclusive=True)


def test_nothing_is_queued_or_saved_in_a_trashed_scene(pipeline, queue, store, project_id, scenes):
    scene = scenes[0]
    loaded = store.load_scene(project_id, scene)
    pipeline.delete_scene(project_id, scene)
    gone = f"^Project '{project_id}' has no such scene$"

    with pytest.raises(SceneNotFoundError, match=gone):
        queue.enqueue_run(project_id, scene, "run_all")
    with pytest.raises(SceneNotFoundError, match=gone):
        queue.enqueue_change(project_id, Action("video", Target.for_shot(scene, "shot_01")), 1, "Slower")
    with pytest.raises(SceneNotFoundError, match=gone):
        pipeline.run_all(project_id, scene)
    # Nor from a copy loaded before: an edit saves the scene whole, a run the output it made.
    with pytest.raises(ConcurrentEditError, match=r"^The scene was deleted$"):
        store.save_scene(project_id, loaded)
    target = Target.for_shot(scene, "shot_01")
    take = store.add_take(project_id, "sound_effect", target, slot := Slot(), data=b"late", extension=".mp3",
                          input_hash="h")
    with pytest.raises(SceneNotFoundError, match=gone):
        store.save_slot(project_id, "sound_effect", target, slot)
    assert not store.media_path(take).exists()


def test_a_scene_something_is_made_in_cant_be_deleted(pipeline, queue, project_id):
    pipeline.new_scene(project_id)
    pipeline.new_scene(project_id)
    job = queue.enqueue_run(project_id, 2, "run_all")
    queue.claim("w")
    # What another scene makes is no matter, unless nothing can be changed beside it (a script).
    assert queue.start_generation(job, Action("video", Target.for_shot(2, "shot_01")), None, exclusive=False) is None
    with pytest.raises(ProjectBusyError):
        pipeline.delete_scene(project_id, 2)
    pipeline.delete_scene(project_id, 1)

    assert pipeline.scenes(project_id) == [2]
    assert not queue.get(job.id).cancel_requested


def test_no_generation_starts_while_a_scene_is_deleted(
    live_pipeline, live_queue, live_sessions, live_project, monkeypatch
):
    # Else one could start between the look for what's being made and the move, to be paid for and then have no scene
    # to be saved in.
    live_pipeline.new_scene(live_project)
    check_editable = trash.check_editable
    free = []

    def look(*args):
        check_editable(*args)
        with live_sessions() as another:
            free.append(another.scalar(select(func.pg_try_advisory_xact_lock(GENERATIONS_LOCK))))

    monkeypatch.setattr(trash, "check_editable", look)
    live_pipeline.delete_scene(live_project, 1)

    assert free == [False]
    with live_sessions() as another:
        assert another.scalar(select(func.pg_try_advisory_xact_lock(GENERATIONS_LOCK)))


def test_a_scene_isnt_deleted_while_a_job_is_queued_in_it(live_pipeline, live_queue, live_sessions, live_project,
                                                           monkeypatch):
    # Else the job could be added just after the scene's others were stopped, and run once the scene is restored.
    live_pipeline.new_scene(live_project)
    add = live_queue._add
    free = []

    def look(*args):
        with live_sessions() as another:
            scene = select(SceneRow.number).where(SceneRow.project_id == live_project)
            free.extend(another.scalars(scene.with_for_update(skip_locked=True)))
        return add(*args)

    monkeypatch.setattr(live_queue, "_add", look)
    live_queue.enqueue_run(live_project, 1, "run_all")
    live_queue.enqueue_change(live_project, SCRIPT_1, 1, "Slower")

    assert free == []


# It's gone from where it was deleted


READS = [path for method, path in PROJECT_ROUTES if method == "GET" and path not in (TRASHED_SCENES, SCRIPT_USES)]


def answers(client, project_id, scene) -> dict[str, tuple[int, bytes]]:
    """What every route that reads something of a project answers, asked for this scene where it reads one."""
    asked = {}
    for path in READS:
        rest = {**REST_OF_PATH, "scene": scene, "step": "keyframe" if "{scene}" in path else "film"}
        params = {"shot": "shot_01", "scene": scene}
        response = client.get(path.format(project_id=project_id, **rest), params=params)
        asked[path] = (response.status_code, response.content)
    return asked


def test_a_project_reads_as_if_a_trashed_scene_were_deleted_for_good(client, pipeline, queue, project_id, kit):
    first, second = made_scene(pipeline, project_id, kit), made_scene(pipeline, project_id, kit, line="He was home.")
    make_film(pipeline, project_id)
    queue.finish(queue.enqueue_run(project_id, second, "run_all").id, "succeeded")
    before = answers(client, project_id, second)
    beside = answers(client, project_id, first)

    assert client.delete(f"/projects/{project_id}/scenes/{second}").status_code == 204
    trashed = answers(client, project_id, second)
    beside_trashed = answers(client, project_id, first)

    changed = {path.removeprefix("/projects/{project_id}") for path in READS if before[path] != trashed[path]}
    assert {"/scenes", "/numbering", "/film", "/costs", "/jobs"} <= changed
    assert all(trashed[path][0] == 404 for path in READS if "{scene}" in path)
    # The other scene is as it was.
    assert {path for path in READS if "{scene}" in path and beside[path] != beside_trashed[path]} == set()

    assert client.post(f"/projects/{project_id}/trash/scenes/{second}/restore").status_code == 204
    assert answers(client, project_id, second) == before

    client.delete(f"/projects/{project_id}/scenes/{second}")
    assert client.delete(f"/projects/{project_id}/trash/scenes/{second}").status_code == 204
    assert answers(client, project_id, second) == trashed


def test_what_a_trashed_scenes_script_uses_is_told_apart(client, pipeline, project_id, scenes):
    first, second = scenes

    def used_by(kind, id):
        uses = client.get(SCRIPT_USES.format(project_id=project_id)).json()
        return [(use["scenes"], use["trashed"]) for use in uses if (use["kind"], use["id"]) == (kind, id)]

    pipeline.delete_scene(project_id, second)
    assert used_by("character", "hero") == [([first], [second])]
    pipeline.delete_scene(project_id, first)
    assert used_by("character", "hero") == used_by("location", "town") == [([], [first, second])]
    pipeline.restore_scene(project_id, first)
    pipeline.delete_scene_for_good(project_id, second)
    assert used_by("character", "hero") == [([first], [])]


def test_only_these_modules_read_scenes_rows():
    # Each has to leave out the trash's or say why it doesn't, so another that reads them is one to consider.
    code = Path(server.__file__).parent
    readers = {
        str(file.relative_to(code)) for file in code.rglob("*.py")
        if "tests" not in file.parts and "SceneRow" in file.read_text()
    }
    assert readers == {"db/tables.py", "production/store.py", "production/jobs.py", "production/trash.py"}


# Restoring


def test_restoring_brings_back_all_of_it(pipeline, store, db_sessions, project_id, kit):
    first = made_scene(pipeline, project_id, kit)
    second = made_scene(pipeline, project_id, kit, line="He was home.")
    make_film(pipeline, project_id)
    before = kept(db_sessions, store, project_id, first)
    assert before[1]

    pipeline.delete_scene(project_id, first)
    assert pipeline.scenes(project_id) == [second]
    assert {status.state for status in pipeline.film(project_id)} == {"stale"}
    pipeline.restore_scene(project_id, first)

    assert kept(db_sessions, store, project_id, first) == before
    assert pipeline.scenes(project_id) == [first, second]
    assert {status.state for status in pipeline.film(project_id)} == {"done"}
    assert pipeline.trashed_scenes(project_id) == []


def test_a_new_scene_never_takes_a_trashed_ones_number(pipeline, project_id):
    for direction in ("Dawn", "Noon", "Dusk"):
        pipeline.new_scene(project_id, direction)
    pipeline.delete_scene(project_id, 3)

    assert pipeline.new_scene(project_id, "Night") == 4
    pipeline.restore_scene(project_id, 3)

    assert [summary.direction for summary in pipeline.scene_summaries(project_id)] == ["Dawn", "Noon", "Dusk", "Night"]


def test_a_number_is_never_given_again(client, pipeline, store, project_id):
    for direction in ("Dawn", "Noon", "Dusk"):
        pipeline.new_scene(project_id, direction)
    loaded = store.load_project(project_id)
    for scene in (3, 2):
        pipeline.delete_scene(project_id, scene)
        pipeline.delete_scene_for_good(project_id, scene)

    # Whatever is saved of the project from a copy that was loaded before, whole or one of its outputs.
    loaded.title = "Another title"
    store.save_project(loaded)
    store.save_slot(project_id, "film", Target.for_project(), Slot(seed=7))
    assert pipeline.new_scene(project_id, "Night") == 4
    pipeline.delete_scene(project_id, 4)
    # A page left open since before scene 3 was deleted for good asks for that one, not for the last one deleted.
    assert client.delete(f"/projects/{project_id}/trash/scenes/3").status_code == 404
    assert [scene.number for scene in pipeline.trashed_scenes(project_id)] == [4]
    pipeline.purge_trash(later(days=31))
    assert pipeline.new_scene(project_id) == 5


# The trash itself


def test_the_trash_lists_its_scenes_the_last_deleted_first(pipeline, db_sessions, project_id, kit):
    script = script_dict(summary="The hero rests.", shots=[shot("Rain"), shot("Sun")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    written = pipeline.new_scene(project_id, "He rests", target_seconds=20)
    pipeline.run(project_id, written, "script")
    planned = pipeline.new_scene(project_id, "Rain falls")
    pipeline.new_scene(project_id)
    other = kit_project(pipeline, "Other Movie")
    pipeline.new_scene(other)
    pipeline.delete_scene(other, 1)
    pipeline.delete_scene(project_id, written)
    with db_sessions.begin() as session:
        session.get(SceneRow, (project_id, written)).trashed_until -= timedelta(days=1)
    pipeline.delete_scene(project_id, planned)

    [last, first] = pipeline.trashed_scenes(project_id)

    assert (last.number, last.direction, last.summary, last.shots) == (planned, "Rain falls", None, 0)
    assert (first.number, first.direction, first.summary, first.shots) == (written, "He rests", "The hero rests.", 2)
    assert abs(last.trashed_until - later(days=30)) < timedelta(minutes=5)
    assert last.trashed_until - first.trashed_until == timedelta(days=1)


def test_the_trash_goes_with_its_project(pipeline, store, db_sessions, project_id, scenes):
    pipeline.delete_scene(project_id, scenes[0])
    pipeline.delete_project(project_id)
    pipeline.delete_project_for_good(project_id)

    with db_sessions() as session:
        assert number_of(session, project_id) == []
    assert not store.media.path(project_id).exists()
    with pytest.raises(ProjectNotFoundError):
        pipeline.trashed_scenes(project_id)


def test_deleting_now_leaves_the_rest_of_the_trash(pipeline, store, db_sessions, queue, project_id, scenes):
    queue.enqueue_run(project_id, scenes[0], "run_all")
    for scene in scenes:
        pipeline.delete_scene(project_id, scene)
    before = kept(db_sessions, store, project_id, scenes[1])

    pipeline.delete_scene_for_good(project_id, scenes[0])

    assert kept(db_sessions, store, project_id, scenes[0]) == ([], {})
    assert kept(db_sessions, store, project_id, scenes[1]) == before
    assert [scene.number for scene in pipeline.trashed_scenes(project_id)] == [scenes[1]]
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(JobRow)) == 0


def test_the_trash_over_the_api(client, pipeline, queue, project_id):
    pipeline.new_scene(project_id, "Dawn")
    pipeline.new_scene(project_id, "Dusk")
    listed = TRASHED_SCENES.format(project_id=project_id)
    assert client.get(listed).json() == []

    assert client.delete(f"/projects/{project_id}/scenes/1").status_code == 204
    [scene] = client.get(listed).json()
    assert {key: scene[key] for key in ("number", "direction", "summary", "shots")} == {
        "number": 1, "direction": "Dawn", "summary": None, "shots": 0,
    }
    assert datetime.fromisoformat(scene["trashed_until"]) > later(days=29)

    # Nothing changes beside a script being written, the trash included.
    job = queue.enqueue_run(project_id, 2, "run", step="script")
    queue.claim("w")
    queue.start_generation(job, SCRIPT_2, None, exclusive=True)
    assert client.post(f"{listed}/1/restore").status_code == 409
    assert client.delete(f"{listed}/1").status_code == 409
    assert client.delete(f"/projects/{project_id}/scenes/2").status_code == 409
    queue.finish(job.id, "succeeded")

    assert client.post(f"{listed}/1/restore").status_code == 204
    assert client.get(listed).json() == []
    for refused in (client.post(f"{listed}/1/restore"), client.delete(f"{listed}/1")):
        assert (refused.status_code, refused.json()) == (404, {"detail": "That scene isn't in the trash"})
    client.delete(f"/projects/{project_id}/scenes/1")
    assert client.delete(f"{listed}/1").status_code == 204
    assert client.get(listed).json() == []
    assert client.get("/projects/nope/trash/scenes").status_code == 404
