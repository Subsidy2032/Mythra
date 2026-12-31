"""The trash for projects (server/production/trash.py): a deleted project stays in it with all that was made for it,
answered everywhere as one that isn't there, until it's restored or deleted for good. What must never happen comes
first: a project that's there, or one just restored, deleted for good; one in the trash that loses its files; anything
made or paid for in one; and a deleted project's ID given to another. That every route answers for one in the trash as
for one that never was is tested with the routes (test_routes.py), and what a demo's guests may do, in test_demo.py."""

import logging
import os
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import kit_mp3, kit_png, kit_project, wav
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.exc import OperationalError
from test_film import made_scene, make_film
from test_trash import answers

import server
from server.costs.ledger import Spent
from server.db.tables import Base, ChargeRow, GenerationRow, JobRow, ProjectRow, SceneRow, TakeRow
from server.production import trash
from server.production.jobs import GENERATIONS_LOCK, CancelRequestedError, ProjectBusyError
from server.production.models import TakeInput
from server.production.store import ConcurrentEditError, ProjectNotFoundError
from server.production.target import Action, Target

TRASHED = "/trash/projects"
NOT_IN_TRASH = "^That project isn't in the trash$"
SCRIPT, VOICE = Action("script", Target.for_scene(1)), Action("voice", Target.for_shot(1, "shot_01"))
IMAGE = Action("reference_image", Target.for_asset("character", "hero"))


def later(days: float) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


def kept(sessions, store, project_id) -> tuple[dict[str, list[dict]], dict[str, bytes]]:
    """All there is of a project: its rows, by table, in every table that says whose a row is, with its outputs'
    takes; and its files."""
    rows = defaultdict(list)
    with sessions() as session:
        for table in Base.metadata.sorted_tables:
            if table is ProjectRow.__table__:
                its = table.c.id == project_id
            elif table is TakeRow.__table__:
                slots = Base.metadata.tables["slots"]
                its = table.c.slot_id.in_(select(slots.c.id).where(slots.c.project_id == project_id))
            elif "project_id" in table.c:
                its = table.c.project_id == project_id
            else:
                continue
            found = session.execute(select(table).where(its).order_by(*table.primary_key.columns))
            rows[table.name] = [dict(row._mapping) for row in found]
    folder = store.media.path(project_id)
    files = {str(file.relative_to(folder)): file.read_bytes() for file in sorted(folder.rglob("*")) if file.is_file()}
    return {table: found for table, found in rows.items() if found}, files


def whole(pipeline, queue, kit, title: str) -> str:
    """A project with something of every kind there is in one: a scene that's put together and one in its trash, the
    whole film, characters, locations and props with their images, both kinds of recording, a track, a graphic, a
    document, and a job."""
    project_id = kit_project(pipeline, title)
    first, second = made_scene(pipeline, project_id, kit), made_scene(pipeline, project_id, kit, line="He was home.")
    make_film(pipeline, project_id)
    pipeline.add_character(project_id, "Keeper", "An old man")
    pipeline.add_prop(project_id, "Can", "A red can", must_match=True)
    pipeline.upload_asset(project_id, "prop", "can", kit_png("can"))
    for speaker in ("keeper", None):
        pipeline.clone_voice(project_id, speaker, wav(), consent_by="alice")
    pipeline.add_track(project_id, "Theme", kit_mp3("theme", 2.0))
    pipeline.add_graphic(project_id, "Logo", kit_png("logo"))
    pipeline.add_document(project_id, "Brief", "Keep it short.")
    queue.finish(queue.enqueue_run(project_id, first, "run_all").id, "succeeded")
    pipeline.delete_scene(project_id, second)
    return project_id


@pytest.fixture
def two(pipeline, queue, kit, kit_catalog) -> tuple[str, str]:
    """Two whole projects."""
    return whole(pipeline, queue, kit, "Test Movie"), whole(pipeline, queue, kit, "Other Movie")


def give_time(sessions, project_id, days: float) -> None:
    """Move the time a project in the trash is deleted for good."""
    with sessions.begin() as session:
        session.get(ProjectRow, project_id).trashed_until += timedelta(days=days)


@contextmanager
def giving_up_on_locks(sessions):
    """Have what waits for another connection's lock fail, rather than wait until that one lets go."""

    def give_up(session, transaction, connection):
        connection.exec_driver_sql("SET LOCAL lock_timeout = '200ms'")

    event.listen(sessions, "after_begin", give_up)
    try:
        yield
    finally:
        event.remove(sessions, "after_begin", give_up)


# Never deleted for good while it's there


def test_a_project_thats_there_cant_be_deleted_for_good(pipeline, store, db_sessions, two):
    before = [kept(db_sessions, store, project) for project in two]

    with pytest.raises(ProjectNotFoundError, match=NOT_IN_TRASH):
        pipeline.delete_project_for_good(two[0])
    # Nor does the purge take one, whatever the time; it takes the scenes in their trash, as it does.
    assert pipeline.purge_trash(later(days=10_000)) == 2

    for project, (rows, files) in zip(two, before, strict=True):
        now = kept(db_sessions, store, project)
        assert set(now[0]) == set(rows)
        assert now[1] == {file: data for file, data in files.items() if not file.startswith("scenes/002/")}
        assert pipeline.load_project(project).id == project


def test_the_purge_takes_only_the_project_whose_time_is_up_with_all_there_is_of_it(
    pipeline, store, db_sessions, project_id, queue, kit
):
    due, trashed, there = (whole(pipeline, queue, kit, title) for title in ("Due", "Trashed", "There"))
    pipeline.delete_project(due)
    pipeline.delete_project(trashed)
    # Deleted ten days later, it has ten more, and so does the scene in its trash.
    give_time(db_sessions, trashed, 10)
    with db_sessions.begin() as session:
        for project in (trashed, there):
            session.get(SceneRow, (project, 2)).trashed_until += timedelta(days=10)
    before = {project: kept(db_sessions, store, project) for project in (due, trashed, there)}
    # Something of every table that says whose a row is, but what's being made, so none is missed below.
    of_projects = {table.name for table in Base.metadata.tables.values() if "project_id" in table.c}
    assert set(before[due][0]) == of_projects - {GenerationRow.__tablename__} | {"projects", "takes"}
    kinds = {file.split("/")[0] for file in before[due][1]}
    assert kinds == {"scenes", "assets", "film", "film_subtitles", "graphics", "tracks", "voice_samples"}
    assert {file.split("/")[1] for file in before[due][1] if file.startswith("voice_samples/")} == {
        "characters", "narrator"}
    with db_sessions() as session:
        charges = session.scalar(select(func.count()).select_from(ChargeRow))

    assert pipeline.purge_trash() == pipeline.purge_trash(later(days=29)) == 0
    assert kept(db_sessions, store, due) == before[due]
    assert pipeline.purge_trash(later(days=31)) == 1

    assert kept(db_sessions, store, due) == ({}, {})
    assert not store.media.path(due).exists()
    assert {project: kept(db_sessions, store, project) for project in (trashed, there)} == {
        project: before[project] for project in (trashed, there)}
    with db_sessions() as session:
        # What it cost stays recorded.
        assert session.scalar(select(func.count()).select_from(ChargeRow)) == charges
    assert pipeline.purge_trash(later(days=31)) == 0


@pytest.mark.parametrize("deleted_again", [False, True])
def test_a_project_restored_as_the_purge_reaches_it_is_kept(
    pipeline, store, db_sessions, two, monkeypatch, deleted_again
):
    pipeline.delete_project(two[0])
    files = kept(db_sessions, store, two[0])[1]
    delete_project = trash.delete_project
    found = []

    def restore_first(store, project_id, *still):
        found.append(project_id)
        trash.restore_project(store, project_id)
        if deleted_again:
            # It's in the trash then, but until another day.
            trash.put_project(store, project_id)
            give_time(db_sessions, project_id, 30)
        return delete_project(store, project_id, *still)

    monkeypatch.setattr(trash, "delete_project", restore_first)
    monkeypatch.setattr(trash, "delete_scene", lambda *args: pytest.fail("Its scenes are another matter"))
    with db_sessions.begin() as session:
        session.execute(update(SceneRow).values(trashed_until=None))

    assert pipeline.purge_trash(later(days=31)) == 0

    assert found == [two[0]]
    assert kept(db_sessions, store, two[0])[1] == files != {}
    assert store.project_exists(two[0]) is not deleted_again


def test_a_project_whose_files_cant_be_deleted_keeps_nothing_else_from_being_purged(
    pipeline, store, db_sessions, two, monkeypatch, caplog
):
    stuck, other = two
    scene = kit_project(pipeline, "A Scene's")
    pipeline.delete_scene(scene, pipeline.new_scene(scene))
    left = {f"{stuck}/{file}" for file in kept(db_sessions, store, stuck)[1]}
    for project in two:
        pipeline.delete_project(project)
    give_time(db_sessions, stuck, -1)
    delete_folder = store.media.delete_folder

    def refuse_the_first(key):
        if key == stuck:
            raise PermissionError("not yours")
        return delete_folder(key)

    monkeypatch.setattr(store.media, "delete_folder", refuse_the_first)

    with caplog.at_level(logging.INFO, logger="server"):
        assert pipeline.purge_trash(later(days=31)) == 2

    assert kept(db_sessions, store, other) == ({}, {})
    assert pipeline.trashed_scenes(scene) == []
    [record] = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert (record.getMessage(), record.fields["project"]) == ("purging a project failed", stuck)
    assert "not yours" in record.fields["error"]
    # Its rows are gone, so another purge doesn't find it; the sweep of orphans finds its files.
    assert pipeline.purge_trash(later(days=31)) == 0
    assert left and left <= set(store.orphaned_media(timedelta(0)))


def test_a_trashed_scene_goes_by_its_own_time_in_a_trashed_project_too(pipeline, store, db_sessions, two):
    # Its second scene was deleted ten days before it was.
    project = two[0]
    pipeline.delete_project(project)
    give_time(db_sessions, project, 10)

    assert pipeline.purge_trash(later(days=31)) == 2
    assert not store.media.path(f"{project}/scenes/002").exists()
    pipeline.restore_project(project)
    assert (pipeline.scenes(project), pipeline.trashed_scenes(project)) == ([1], [])
    assert store.media.path(f"{project}/scenes/001").exists()


# Its files are kept


def test_the_orphans_sweep_leaves_a_trashed_projects_files(pipeline, store, db_sessions, two):
    before = kept(db_sessions, store, two[0])
    pipeline.delete_project(two[0])
    orphan = f"{two[0]}/scenes/001/orphan.mp3"
    store.media.write(orphan, b"a take that was never saved")
    old = time.time() - 40 * 24 * 3600
    for key in store.media.keys():
        os.utime(store.media.path(key), (old, old))

    assert store.delete_orphaned_media() == [orphan]

    pipeline.restore_project(two[0])
    assert kept(db_sessions, store, two[0]) == before


# Nothing is made in it


def test_deleting_a_project_stops_its_jobs_and_no_others(pipeline, queue, project_id):
    other = kit_project(pipeline, "Other Movie")
    for project in (project_id, other):
        pipeline.new_scene(project)
        pipeline.add_character(project, "Hero", "A tired traveller")
    running = queue.enqueue_run(project_id, 1, "run_all")
    assert queue.claim("w").id == running.id
    queued = [queue.enqueue_run(project_id, 1, "redo", step="voice"),
              queue.enqueue_asset(project_id, "character", "hero"), queue.enqueue_film(project_id)]
    beside = [queue.enqueue_run(other, 1, "run_all"), queue.enqueue_asset(other, "character", "hero"),
              queue.enqueue_film(other)]
    finished = queue.enqueue_run(project_id, 1, "redo", step="script")
    queue.finish(finished.id, "succeeded")

    pipeline.delete_project(project_id)

    for restored in (False, True):
        if restored:
            # Restoring starts nothing again: nothing is paid for that no one asked for.
            pipeline.restore_project(project_id)
        assert (queue.get(running.id).status, queue.get(running.id).cancel_requested) == ("running", True)
        assert [queue.get(job.id).status for job in queued] == ["cancelled"] * 3
        assert all(queue.get(job.id).finished_at is not None for job in queued)
        assert queue.get(finished.id).status == "succeeded"
        assert [(queue.get(job.id).status, queue.get(job.id).cancel_requested) for job in beside] == [
            ("queued", False)] * 3
        with pytest.raises(CancelRequestedError):
            queue.start_generation(running, SCRIPT, None, exclusive=True)


def test_nothing_is_queued_or_saved_in_a_trashed_project(pipeline, queue, store, two, kit):
    project = two[0]
    loaded = store.load_project(project)
    pipeline.delete_project(project)
    gone = f"^No project '{project}'$"
    calls = len(kit.calls)

    image = Action("reference_image", Target.for_asset("character", "hero"))
    for queue_one in (
        lambda: queue.enqueue_run(project, 1, "run_all"),
        lambda: queue.enqueue_asset(project, "character", "hero"),
        lambda: queue.enqueue_film(project),
        lambda: queue.enqueue_change(project, Action("video", Target.for_shot(1, "shot_01")), 1, "Slower"),
        lambda: queue.enqueue_change(project, image, 1, "Darker", references=[TakeInput(output="x", take=1)]),
        lambda: pipeline.run_all(project, 1),
        lambda: pipeline.run_target(project, None, image, redo=True),
        lambda: pipeline.new_scene(project),
    ):
        with pytest.raises(ProjectNotFoundError, match=gone):
            queue_one()
    # Nor is the project saved from a copy loaded before.
    with pytest.raises(ConcurrentEditError, match=f"^Project '{project}' was deleted$"):
        store.save_project(loaded)
    assert len(kit.calls) == calls


@pytest.mark.parametrize(("action", "exclusive"), [(VOICE, False), (SCRIPT, True), (IMAGE, False),
                                                   (Action("film", Target.for_project()), False)])
def test_a_project_something_is_made_in_cant_be_deleted(client, pipeline, queue, project_id, action, exclusive):
    pipeline.new_scene(project_id)
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    if action.target.is_asset:
        job = queue.enqueue_asset(project_id, "character", "hero")
    elif action.target.is_project:
        job = queue.enqueue_film(project_id)
    else:
        job = queue.enqueue_run(project_id, 1, "run_all")
    queue.claim("w")
    waiting = queue.enqueue_run(project_id, 1, "run_all")
    assert queue.start_generation(job, action, None, exclusive) is None

    with pytest.raises(ProjectBusyError):
        pipeline.delete_project(project_id)
    refused = client.delete(f"/projects/{project_id}")

    assert refused.status_code == 409
    assert f"Job {job.id} is making the {action.step}" in refused.json()["detail"]
    assert pipeline.load_project(project_id).id == project_id
    # Its jobs go on.
    assert not queue.get(job.id).cancel_requested
    assert queue.get(waiting.id).status == "queued"


def test_no_generation_starts_and_no_job_is_queued_while_a_project_is_deleted(
    live_pipeline, live_sessions, live_project, monkeypatch
):
    # Else one could start between the look for what's being made and the move, to be paid for and never seen; or a
    # job be added once the others were stopped, and run as the project is restored.
    check_editable = trash.check_editable
    free = []

    def look(*args):
        check_editable(*args)
        with live_sessions() as another:
            free.append(another.scalar(select(func.pg_try_advisory_xact_lock(GENERATIONS_LOCK))))
            project = select(ProjectRow.id).where(ProjectRow.id == live_project)
            # What queuing a job in it asks for.
            locked = project.with_for_update(read=True, key_share=True, skip_locked=True)
            free.append(another.scalar(locked))

    monkeypatch.setattr(trash, "check_editable", look)
    live_pipeline.delete_project(live_project)

    assert free == [False, None]


@pytest.mark.parametrize("deleted_first", [True, False])
def test_a_job_queued_as_its_project_is_deleted_isnt_run(
    live_pipeline, live_queue, live_sessions, live_project, at_once, deleted_first
):
    live_pipeline.new_scene(live_project)

    def queue_one():
        live_queue.enqueue_run(live_project, 1, "run_all")

    def delete_it():
        live_pipeline.delete_project(live_project)

    if deleted_first:
        # It waits for the deletion, and then there's no project for it.
        with pytest.raises(ProjectNotFoundError, match=f"^No project '{live_project}'$"):
            at_once.run(delete_it, queue_one)
    else:
        at_once.run(queue_one, delete_it)

    with live_sessions() as session:
        assert list(session.scalars(select(JobRow.status))) == ([] if deleted_first else ["cancelled"])


def test_queuing_a_job_takes_the_project_before_its_scene(live_pipeline, live_queue, live_sessions, live_project):
    # As a deletion does, or each could hold what the other waits for.
    live_pipeline.new_scene(live_project)

    with live_sessions() as holder:
        holder.execute(select(ProjectRow.id).where(ProjectRow.id == live_project).with_for_update())
        with giving_up_on_locks(live_sessions), pytest.raises(OperationalError, match="lock timeout") as waited:
            live_queue.enqueue_run(live_project, 1, "run_all")
    assert "FROM projects" in (waited.value.statement or "")


def test_a_heartbeat_passes_over_a_job_thats_being_stopped(live_pipeline, live_queue, live_sessions, live_project):
    # Waiting for it, with the others' rows held, could be waiting for a deletion that waits for one of those.
    live_pipeline.new_scene(live_project)
    jobs = [live_queue.enqueue_run(live_project, 1, "run_all") for _ in range(2)]
    for _ in jobs:
        live_queue.claim("w")
    before = [live_queue.get(job.id).heartbeat_at for job in jobs]

    with live_sessions() as holder:
        holder.execute(select(JobRow.id).where(JobRow.id == jobs[0].id).with_for_update())
        with giving_up_on_locks(live_sessions):
            live_queue.heartbeat([job.id for job in jobs])

    held, beaten = [live_queue.get(job.id).heartbeat_at for job in jobs]
    assert held == before[0]
    assert beaten > before[1]


# Its ID is never given again


def test_a_deleted_projects_id_is_never_given_again(client, pipeline, project_id):
    def create(**chosen):
        made = client.post("/projects", json={"title": "Test Movie", "premise": "Another", **chosen})
        return made.status_code, made.json().get("id") or made.json()["detail"]

    taken = "Project 'test-movie' was deleted, and a deleted project's ID isn't given again"
    client.delete(f"/projects/{project_id}")
    assert create() == (201, "test-movie-2")
    assert create(id=project_id) == (400, taken)

    pipeline.delete_project_for_good(project_id)
    client.delete("/projects/test-movie-2")
    assert create() == (201, "test-movie-3")
    assert create(id=project_id) == (400, taken)
    # Nor is one of an ID chosen for it, by the purge, or by a page left open since before.
    assert create(id="chosen") == (201, "chosen")
    client.delete("/projects/chosen")
    pipeline.purge_trash(later(days=31))
    assert create(id="chosen") == (400, taken.replace("test-movie", "chosen"))
    for gone in (project_id, "chosen"):
        assert client.delete(f"{TRASHED}/{gone}").status_code == client.get(f"/projects/{gone}").status_code == 404
    # The project that's there now is told of as before.
    assert create() == (400, "Project 'Test Movie' already exists")


def test_a_project_created_as_its_id_is_deleted_for_good_gets_another(pipeline, store, project_id, monkeypatch):
    # The ID was looked up before the project that had it was there at all.
    look_up = store.project_title
    monkeypatch.setattr(store, "project_title", lambda project_id: None)
    pipeline.delete_project(project_id)
    pipeline.delete_project_for_good(project_id)

    with pytest.raises(ConcurrentEditError, match=f"^Project '{project_id}' was deleted$"):
        pipeline.create_project("Test Movie", "Another", project_id=project_id)
    asked = iter([lambda project_id: None])
    monkeypatch.setattr(store, "project_title", lambda project_id: next(asked, look_up)(project_id))
    assert pipeline.create_project("Test Movie", "Another").id == "test-movie-2"


# It's gone, and comes back


def test_a_trashed_project_is_in_no_list_and_back_in_its_place(client, pipeline, db_sessions, project_id):
    other = kit_project(pipeline, "Other Movie")
    last = kit_project(pipeline, "Last Movie")
    with db_sessions.begin() as session:
        for days, project in enumerate((project_id, other, last)):
            session.get(ProjectRow, project).created_at += timedelta(days=days)

    def listed():
        return [project["id"] for project in client.get("/projects").json()]

    assert listed() == [last, other, project_id]
    client.delete(f"/projects/{other}")
    assert listed() == [last, project_id]
    client.post(f"{TRASHED}/{other}/restore")
    assert listed() == [last, other, project_id]


def test_restoring_brings_back_all_of_it(client, pipeline, store, db_sessions, two):
    project = two[0]
    before = kept(db_sessions, store, project), answers(client, project, 1)

    assert client.delete(f"/projects/{project}").status_code == 204
    trashed = answers(client, project, 1)
    assert {answer[0] for answer in trashed.values()} == {404}
    assert client.post(f"{TRASHED}/{project}/restore").status_code == 204

    assert (kept(db_sessions, store, project), answers(client, project, 1)) == before
    assert {answer[0] for answer in before[1].values()} >= {200}


def test_a_suggestion_for_a_trashed_project_asks_no_model(client, pipeline, db_sessions, project_id, kit):
    client.delete(f"/projects/{project_id}")
    draft = {"title": "Test Movie", "premise": "A traveller"}

    refused = client.post("/suggestions", json={"field": "premise", "draft": draft, "project_id": project_id})

    assert (refused.status_code, refused.json()) == (404, {"detail": f"No project '{project_id}'"})
    assert kit.calls == []
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(ChargeRow)) == 0


def test_only_these_modules_read_projects_rows():
    # Each has to leave out the trash's or say why it doesn't, so another that reads them is one to consider.
    code = Path(server.__file__).parent
    readers = {
        str(file.relative_to(code)) for file in code.rglob("*.py")
        if "tests" not in file.parts and "ProjectRow" in file.read_text().replace("DeletedProjectRow", "")
    }
    assert readers == {"db/tables.py", "production/store.py", "production/trash.py"}


# The trash itself


def test_the_trash_over_the_api(client, priced, pipeline, queue, db_sessions, kit, kit_catalog):
    assert client.get(TRASHED).json() == []
    project = kit_project(priced, "Test Movie")
    for direction in ("Dawn", "Noon", "Dusk"):
        priced.new_scene(project, direction)
    priced.run(project, 1, "script")
    cost = priced.ledger.project_spending(project).total.cost
    assert cost > 0
    # One of its scenes was deleted before.
    client.delete(f"/projects/{project}/scenes/3")
    empty = pipeline.create_project("Spots", "Ads", workflow="clip").id
    kept_one = kit_project(pipeline, "Kept Movie")

    assert client.delete(f"/projects/{project}").status_code == 204
    give_time(db_sessions, project, -1)
    assert client.delete(f"/projects/{empty}").status_code == 204
    assert client.delete(f"/projects/{empty}").status_code == 404

    # The last deleted first.
    [last, first] = client.get(TRASHED).json()
    until = datetime.fromisoformat(last.pop("trashed_until")), datetime.fromisoformat(first.pop("trashed_until"))
    assert abs(until[0] - later(days=30)) < timedelta(minutes=5)
    assert until[0] - until[1] == timedelta(days=1)
    nothing = {"cost": 0.0, "unpriced": 0, "unrecorded": 0}
    film = {"project": "film", "projects": "films", "scene": "scene", "scenes": "scenes"}
    clip = {"project": "series", "projects": "series", "scene": "clip", "scenes": "clips"}
    assert last == {"id": empty, "title": "Spots", "names": clip, "scenes": 0, "currency": "USD", "spent": nothing}
    assert first == {"id": project, "title": "Test Movie", "names": film, "scenes": 2, "currency": "USD",
                     "spent": {**nothing, "cost": float(cost)}}

    not_there = (404, {"detail": "That project isn't in the trash"})
    for missing in (kept_one, "no-such-film"):
        for refused in (client.post(f"{TRASHED}/{missing}/restore"), client.delete(f"{TRASHED}/{missing}")):
            assert (refused.status_code, refused.json()) == not_there
    assert client.post(f"{TRASHED}/{project}/restore").status_code == 204
    assert client.delete(f"{TRASHED}/{empty}").status_code == 204
    assert client.get(TRASHED).json() == []
    assert client.post(f"{TRASHED}/{empty}/restore").status_code == 404
    assert client.get(f"/projects/{project}").json()["title"] == "Test Movie"


def test_what_was_spent_on_projects_is_what_each_projects_costs_say(priced, db_sessions, kit, kit_catalog):
    projects = [kit_project(priced, title) for title in ("One", "Two", "Three")]
    for project in projects[:2]:
        priced.new_scene(project)
        priced.run(project, 1, "script")
    priced.run(projects[0], 1, "script")
    # The second's take was made before costs were recorded, and one of the first's calls had no price.
    with db_sessions.begin() as session:
        session.execute(delete(ChargeRow).where(ChargeRow.project_id == projects[1]))
        session.add(ChargeRow(project_id=projects[0], kind="suggestion", model="kit/kit-text", usage={},
                              succeeded=True))

    spent = priced.ledger.spent_on(projects)

    assert spent == {project: priced.ledger.project_spending(project).total for project in projects}
    assert spent[projects[1]] == Spent(Decimal(0), unrecorded=1)
    assert (spent[projects[0]].unpriced, spent[projects[2]]) == (1, Spent())
    assert priced.ledger.spent_on([]) == {}
