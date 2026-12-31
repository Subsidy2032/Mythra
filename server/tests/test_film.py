"""The whole film: a project's scenes put together in story order as one video with its captions
(server/production/steps/film_step.py). How scenes' videos are joined is tested on join itself, in test_assembly.py."""

import io
import json

import av
import pytest
from conftest import kit_project, produce, script_dict, shot
from sqlalchemy import select, update

from server.clients.mock_client.mock_mp4 import mp4_shape
from server.constants.ai_platforms import ModelType
from server.db.tables import SlotRow, TakeRow
from server.production.captions import read_webvtt
from server.production.models import Edge
from server.production.pipeline import StepNotReadyError
from server.production.target import Action, Target

FILM, CAPTIONS = Action("film", Target.for_project()), Action("film_subtitles", Target.for_project())


def made_scene(pipeline, project_id, kit, line="Nobody expected him back."):
    """A scene of one narrated shot, put together: the kit's voices last 3 s, so it runs 4 s."""
    script = script_dict(shots=[shot("The town at dawn", location="town", line=line)])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def make_film(pipeline, project_id):
    """Make what the film's job makes, as it does: what needs work, its captions first."""
    for action in pipeline.film_actions(project_id):
        pipeline.run_target(project_id, None, action)


def film_states(pipeline, project_id):
    return {status.step: status.state for status in pipeline.film(project_id)}


def inputs(pipeline, project_id, step):
    return [each.output for each in pipeline.slot(project_id, None, step).selected_take().inputs]


def test_the_film_waits_for_every_scene_to_be_put_together(pipeline, project_id, kit):
    made_scene(pipeline, project_id, kit)
    waiting = pipeline.new_scene(project_id)

    statuses = pipeline.film(project_id)
    assert [(status.step, status.state, status.ready) for status in statuses] == [
        ("film_subtitles", "pending", False),
        ("film", "pending", False),
    ]
    # Each says which scenes it waits for, which the film's job doesn't make.
    assert [status.waits_for for status in statuses] == [[Action("assembly", Target.for_scene(waiting))]] * 2
    assert statuses[0].message == "Scene 2 isn't put together yet"
    with pytest.raises(StepNotReadyError, match="Put scene 2 together first"):
        pipeline.check_film_job(project_id)
    with pytest.raises(StepNotReadyError, match="waits on scene for scene 2"):
        pipeline.run_target(project_id, None, CAPTIONS)


def test_the_film_joins_the_scenes_in_order_without_a_model(pipeline, project_id, kit):
    first = made_scene(pipeline, project_id, kit)
    second = made_scene(pipeline, project_id, kit, line="He was home.")
    pipeline.check_film_job(project_id)
    calls = len(kit.calls)

    make_film(pipeline, project_id)

    assert len(kit.calls) == calls
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}
    take = pipeline.slot(project_id, None, "film").selected_take()
    assert (take.duration_seconds, take.model) == (8, None)
    assert mp4_shape(pipeline.read_take(project_id, None, "film")) == (8.0, 160, 90)
    # It's made from each scene's video and the joined captions, those from what each scene was put together with.
    assert inputs(pipeline, project_id, "film") == ["scenes/1/assembly", "scenes/2/assembly", "film_subtitles"]
    assert inputs(pipeline, project_id, "film_subtitles") == ["scenes/1/subtitles", "scenes/2/subtitles"]
    # The second scene's captions come 4 s later, after the first scene.
    scenes = [read_webvtt(pipeline.read_take(project_id, scene, "subtitles")) for scene in (first, second)]
    expected = [(cue.start, cue.end, cue.text, f"scene-1-{cue.id}") for cue in scenes[0]] + [
        (cue.start + 4, cue.end + 4, cue.text, f"scene-2-{cue.id}") for cue in scenes[1]
    ]
    captions = read_webvtt(pipeline.read_take(project_id, None, "film_subtitles"))
    assert [(cue.start, cue.end, cue.text, cue.id) for cue in captions] == expected
    assert any("He was home." in cue.text for cue in captions)
    with av.open(io.BytesIO(pipeline.read_take(project_id, None, "film")), "r") as source:
        assert source.streams.subtitles


def test_an_up_to_date_film_isnt_made_again(pipeline, project_id, kit):
    made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    with pytest.raises(ValueError, match="The film is up to date"):
        pipeline.check_film_job(project_id)


def test_the_film_goes_stale_when_a_scene_is_put_together_again(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    # Changing how the scene ends puts its video out of date, but the film is made from the one in use, so it's
    # still up to date, though it couldn't be made now.
    pipeline.set_edges(project_id, scene, Edge(), Edge(fade_seconds=0.5))
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}
    assert [status.ready for status in pipeline.film(project_id)] == [False, False]

    # Put together again, the scene's new video makes the film stale; its captions didn't change.
    produce(pipeline, project_id, scene)
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "stale"}
    make_film(pipeline, project_id)
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}
    assert pipeline.slot(project_id, None, "film").selected == 2


def test_the_film_goes_stale_when_a_scene_is_added_or_deleted(pipeline, project_id, kit):
    made_scene(pipeline, project_id, kit)
    second = made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    added = pipeline.new_scene(project_id)
    statuses = pipeline.film(project_id)
    assert [(status.state, status.message) for status in statuses] == [
        ("stale", "Scene 3 isn't put together yet"),
        ("stale", "Scene 3 isn't put together yet"),
    ]
    # Deleting it again leaves the film as it was made.
    pipeline.delete_scene(project_id, added)
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}

    pipeline.delete_scene(project_id, second)
    assert film_states(pipeline, project_id) == {"film_subtitles": "stale", "film": "stale"}
    make_film(pipeline, project_id)
    assert pipeline.slot(project_id, None, "film").selected_take().duration_seconds == 4


def test_a_new_loudness_makes_the_film_stale_and_wait_for_its_scenes(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    pipeline.update_project(project_id, loudness="ebu_r128")
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "stale"}
    assert pipeline.film(project_id)[1].waits_for == [Action("assembly", Target.for_scene(scene))]
    produce(pipeline, project_id, scene)
    assert pipeline.film(project_id)[1].ready


def test_a_film_without_scenes_has_nothing_to_make(pipeline, project_id):
    assert film_states(pipeline, project_id) == {"film_subtitles": "skipped", "film": "skipped"}
    with pytest.raises(ValueError, match="The film has no scenes yet"):
        pipeline.check_film_job(project_id)


def test_the_films_downloads_are_named_after_the_project(pipeline, project_id, kit):
    made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    assert pipeline.take_file(project_id, None, "film").filename == "test-movie.mp4"
    assert pipeline.take_file(project_id, None, "film_subtitles").filename == "test-movie.vtt"
    srt = pipeline.take_file(project_id, None, "film_subtitles", format="srt")
    assert (srt.filename, srt.data[:2]) == ("test-movie.srt", b"1\n")


def test_the_films_takes_are_the_projects(pipeline, store, project_id, kit):
    made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)

    take = pipeline.slot(project_id, None, "film").selected_take()
    assert take.media_key == "test-movie/film/take_01.mp4"
    assert "film" in store.load_project(project_id).project_slots
    # Deleting a bible entry leaves them alone.
    pipeline.delete_entry(project_id, "character", "hero")
    assert pipeline.slot(project_id, None, "film").selected == 1


def test_the_film_isnt_a_scenes_output(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)

    with pytest.raises(ValueError, match="film is the whole film's, not a scene's"):
        pipeline.slot(project_id, scene, "film")
    with pytest.raises(ValueError, match="film is the whole film's, not a scene's"):
        pipeline.run(project_id, scene, "film")
    with pytest.raises(ValueError, match="assembly is made in a scene, so a scene is needed"):
        pipeline.slot(project_id, None, "assembly")
    # A scene's status and run leave the film out.
    assert not any(status.target.is_project for status in pipeline.status(project_id, scene))


def test_only_a_film_puts_its_scenes_together(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Spots", workflow="commercial")
    pipeline.new_scene(project_id)

    assert pipeline.film(project_id) == []
    with pytest.raises(ValueError, match=r"workflow \(Commercial campaign\) doesn't put its spots together as one"):
        pipeline.check_film_job(project_id)
    with pytest.raises(ValueError, match="Film isn't part of this campaign's workflow"):
        pipeline.slot(project_id, None, "film")


# Jobs


def test_a_job_makes_the_film(pipeline, queue, worker, project_id, kit):
    made_scene(pipeline, project_id, kit)
    made_scene(pipeline, project_id, kit)
    job = queue.enqueue_film(project_id)
    assert (job.kind, job.scene, job.step) == ("make_film", None, None)

    finished = worker.run_once()

    assert (finished.id, finished.status, finished.error) == (job.id, "succeeded", None)
    assert finished.progress == [{"step": "film_subtitles"}, {"step": "film"}]
    assert film_states(pipeline, project_id) == {"film_subtitles": "done", "film": "done"}


def test_a_job_makes_only_what_needs_work(pipeline, queue, worker, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    make_film(pipeline, project_id)
    pipeline.set_edges(project_id, scene, Edge(), Edge(fade_seconds=0.5))
    produce(pipeline, project_id, scene)
    queue.enqueue_film(project_id)

    finished = worker.run_once()

    assert (finished.status, finished.progress) == ("succeeded", [{"step": "film"}])


def test_a_film_job_for_scenes_not_put_together_fails_saying_so(pipeline, queue, worker, project_id, kit):
    made_scene(pipeline, project_id, kit)
    pipeline.new_scene(project_id)
    queue.enqueue_film(project_id)

    finished = worker.run_once()

    assert finished.status == "failed"
    assert "waits on scene for scene 2 (not made yet)" in finished.error


def test_a_film_job_that_cant_time_a_scene_fails_saying_so(pipeline, queue, unwaiting_worker, project_id, kit,
                                                           db_sessions):
    scene = made_scene(pipeline, project_id, kit)
    # As a scene put together before takes recorded their length is.
    with db_sessions.begin() as session:
        slots = select(SlotRow.id).where(SlotRow.project_id == project_id, SlotRow.step == "assembly")
        session.execute(update(TakeRow).where(TakeRow.slot_id.in_(slots)).values(duration_seconds=None))
    assert pipeline.slot(project_id, scene, "assembly").selected_take().duration_seconds is None
    assert [status.ready for status in pipeline.film(project_id)] == [True, False]
    queue.enqueue_film(project_id)

    finished = unwaiting_worker.run_job()

    # The film itself is made from the captions this job was to make first, so it's left out with them.
    assert (finished.status, finished.progress) == ("failed", [])
    assert finished.error == (
        "Film subtitles failed for the whole film: Scene 1's length isn't known; put it together again"
    )
    # The film's outputs are of no scene and no asset, so the one it failed at is told by its step alone.
    assert finished.failure == {
        "step": "film_subtitles", "reason": "Scene 1's length isn't known; put it together again", "more": 0,
        "rest_made": False,
    }


def test_a_film_job_covers_the_films_outputs_only(queue, project_id):
    job = queue.enqueue_film(project_id)

    assert job.covers(FILM, True) and job.covers(CAPTIONS, True)
    assert not job.covers(FILM, False)
    assert not job.covers(Action("assembly", Target.for_scene(1)), True)


def test_scene_jobs_refuse_the_films_steps(queue, project_id, pipeline):
    scene = pipeline.new_scene(project_id)
    with pytest.raises(ValueError, match="film is the whole film's; queue a job that makes the film"):
        queue.enqueue_run(project_id, scene, "run", step="film")


# The API


def test_the_film_through_the_api(client, pipeline, project_id, kit, worker):
    made_scene(pipeline, project_id, kit)
    second = pipeline.new_scene(project_id)

    film = client.get(f"/projects/{project_id}/film").json()
    assert [(status["step"], status["state"]) for status in film] == [
        ("film_subtitles", "pending"), ("film", "pending"),
    ]
    target = {**dict.fromkeys(("shot", "effect", "asset_kind", "asset_id", "image")), "scene": second}
    assert film[1]["waits_for"] == [{"step": "assembly", "target": target}]
    refused = client.post(f"/projects/{project_id}/film/jobs")
    assert (refused.status_code, refused.json()["detail"]) == (409, "Put scene 2 together first")

    pipeline.delete_scene(project_id, second)
    queued = client.post(f"/projects/{project_id}/film/jobs")
    assert (queued.status_code, queued.json()["kind"]) == (202, "make_film")
    worker.run_once()

    slot = client.get(f"/projects/{project_id}/slots/film").json()
    assert (slot["selected"], len(slot["takes"])) == (1, 1)
    video = client.get(f"/projects/{project_id}/slots/film/file", params={"download": True})
    assert video.headers["content-disposition"] == 'attachment; filename="test-movie.mp4"'
    srt = client.get(f"/projects/{project_id}/slots/film_subtitles/file", params={"download": True, "format": "srt"})
    assert (srt.status_code, srt.headers["content-disposition"]) == (200, 'attachment; filename="test-movie.srt"')
    costs = client.get(f"/projects/{project_id}/slots/film/costs").json()
    assert costs["output"]["per_take"] == 0
    assert client.put(f"/projects/{project_id}/slots/film/selected", json={"take": 1}).status_code == 204
    up_to_date = client.post(f"/projects/{project_id}/film/jobs")
    assert (up_to_date.status_code, up_to_date.json()["detail"]) == (400, "The film is up to date")
    # Not a scene's output.
    assert client.get(f"/projects/{project_id}/scenes/1/slots/film").status_code == 400


def test_a_scene_isnt_deleted_while_the_film_is_being_made(client, pipeline, queue, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    queue.enqueue_film(project_id)
    job = queue.claim("w")
    assert queue.start_generation(job, FILM, None, False) is None

    deleted = client.delete(f"/projects/{project_id}/scenes/{scene}")

    assert deleted.status_code == 409
