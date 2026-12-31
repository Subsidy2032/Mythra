"""The whole film: a project's scenes put together in story order as one video with its captions
(server/production/steps/film_step.py). How scenes' videos are joined is tested on join itself, in test_assembly.py."""

import io
import json

import av
import pytest
from conftest import KIT_PRICES, kit_project, produce, script_dict, shot, states, wav
from sqlalchemy import select, update

from server.clients.mock_client.mock_image_client import MockImageClient
from server.clients.mock_client.mock_mp4 import mp4_shape
from server.constants.ai_platforms import ModelType
from server.costs.prices import Prices
from server.db.tables import SlotRow, TakeRow
from server.production.captions import read_webvtt
from server.production.models import Edge
from server.production.pipeline import Pipeline, StepFailedError, StepNotReadyError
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


def behind(pipeline, project_id):
    """What each scene's video in use is behind, and whether bringing it up to date can cost something."""
    return [(each.video_behind, each.update_can_cost) for each in pipeline.scene_summaries(project_id)]


def rewrite_line(pipeline, project_id, scene, line):
    """Rewrite the line of the scene's first shot by hand."""
    script = pipeline.script(project_id, scene)
    script.shots[0].line = line
    pipeline.edit_script(project_id, scene, script)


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


# What the film shows as it was: scenes that aren't up to date under a film that is


@pytest.fixture
def priced_id(priced, kit, kit_catalog):
    """A project whose models have prices."""
    return kit_project(priced, "Costly")


def test_a_scene_says_what_its_video_is_behind(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)
    made_scene(priced, priced_id, kit)
    make_film(priced, priced_id)
    assert behind(priced, priced_id) == [([], False)] * 2

    # How it ends is put together without a model.
    priced.set_edges(priced_id, scene, Edge(), Edge(fade_seconds=0.5))
    assert film_states(priced, priced_id) == {"film_subtitles": "done", "film": "done"}
    assert behind(priced, priced_id) == [(["assembly"], False), ([], False)]

    produce(priced, priced_id, scene)
    assert behind(priced, priced_id) == [([], False)] * 2


def test_a_rewritten_line_is_said_though_the_scene_and_the_film_are_done(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)
    make_film(priced, priced_id)

    rewrite_line(priced, priced_id, scene, "Everybody expected him back.")

    # Both are made from the voice in use, which hasn't changed yet.
    assert states(priced, priced_id, scene, "assembly") == {("assembly", None): "done"}
    assert film_states(priced, priced_id) == {"film_subtitles": "done", "film": "done"}
    assert all(status.ready for status in priced.film(priced_id))
    assert behind(priced, priced_id) == [(["voice", "subtitles"], True)]
    # Put out of date itself, the scene is behind the same, and its own step.
    priced.set_edges(priced_id, scene, Edge(), Edge(fade_seconds=0.5))
    assert behind(priced, priced_id) == [(["voice", "subtitles", "assembly"], True)]


def test_what_a_scenes_video_is_behind_is_found_through_what_is_done(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)

    # Another seed for the town is only its own image's: the shot's keyframe and video are done, and made from it.
    priced.set_entry_seed(priced_id, "location", "town", 7)

    assert {step for (step, _), state in states(priced, priced_id, scene).items() if state == "stale"} == {
        "reference_image"
    }
    assert behind(priced, priced_id) == [(["reference_image"], True)]
    priced.set_edges(priced_id, scene, Edge(), Edge(fade_seconds=0.5))
    assert behind(priced, priced_id) == [(["reference_image", "assembly"], True)]


def test_a_scene_never_put_together_has_no_video_to_be_behind(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    assert behind(pipeline, project_id) == [(None, False)]
    pipeline.run(project_id, scene, "script")
    assert behind(pipeline, project_id) == [(None, False)]


def refuse(request):
    raise ValueError("not today")


def test_a_new_take_that_fails_leaves_a_scene_as_up_to_date_as_it_was(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)

    kit.handlers[ModelType.VIDEO] = refuse
    with pytest.raises(StepFailedError):
        priced.redo(priced_id, scene, "video", "shot_01")

    # The clip in use is still what its step would make, so the scene shows what it would.
    assert states(priced, priced_id, scene, "video") == {("video", "shot_01"): "failed"}
    assert behind(priced, priced_id) == [([], False)]
    # What the clip is made from is still looked at.
    priced.set_entry_seed(priced_id, "location", "town", 7)
    assert behind(priced, priced_id) == [(["reference_image"], True)]


def test_a_run_that_makes_a_failed_take_again_can_cost(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)
    kit.handlers[ModelType.VIDEO] = refuse
    with pytest.raises(StepFailedError):
        priced.redo(priced_id, scene, "video", "shot_01")

    # Only the scene has to be put together again, but that waits for the clip, which a run makes again first.
    priced.set_edges(priced_id, scene, Edge(), Edge(fade_seconds=0.5))

    assert behind(priced, priced_id) == [(["assembly"], True)]


def test_an_output_that_failed_and_is_out_of_date_leaves_the_scenes_video_behind(priced, priced_id, kit):
    scene = made_scene(priced, priced_id, kit)
    rewrite_line(priced, priced_id, scene, "Everybody expected him back.")
    kit.handlers[ModelType.SPEECH] = refuse
    with pytest.raises(StepFailedError):
        priced.run(priced_id, scene, "voice")

    assert states(priced, priced_id, scene, "voice") == {("voice", "shot_01"): "failed"}
    assert behind(priced, priced_id) == [(["voice", "subtitles"], True)]


def test_a_tracks_new_audio_costs_nothing_to_bring_a_scene_up_to_date_with(priced, priced_id, kit):
    priced.add_track(priced_id, "Jingle", wav(2.0))
    script = script_dict(shots=[shot("The town at dawn", location="town")])
    script["music"] = {"needed": True, "description": "", "track": "jingle"}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    produce(priced, priced_id, priced.new_scene(priced_id))

    priced.replace_track_file(priced_id, "jingle", wav(3.0))

    # Music has a model, but a track is copied in without it.
    assert behind(priced, priced_id) == [(["music"], False)]


def test_what_may_be_made_again_counts_toward_what_bringing_a_scene_up_to_date_can_cost(priced, priced_id, kit):
    shots = [
        shot("The hero in town", characters=["hero"], location="town"),
        shot("The hero looks up", characters=["hero"], location="town", match_shot=1, crop=True),
    ]
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=shots))
    # A picture that can be cropped, which the kit's isn't.
    kit.handlers[ModelType.IMAGE] = lambda request: MockImageClient.OUTPUTS[0]
    scene = priced.new_scene(priced_id)
    produce(priced, priced_id, scene)
    assert behind(priced, priced_id) == [([], False)]

    crop = {"crop": {"x": 0.5, "y": 0.5, "width": 0.5}}
    priced.set_settings(priced_id, scene, "keyframe", crop, shot="shot_02")

    # The keyframe is cut out without a model, but the shot's video is made from it.
    assert behind(priced, priced_id) == [(["keyframe"], True)]


def test_models_that_cost_nothing_bring_a_scene_up_to_date_for_nothing(store, keys, kit, kit_catalog):
    prices = Prices.parse({**KIT_PRICES, "platforms": {"kit": {"billing": "free"}}})
    free = Pipeline(store, prices=prices, keys=keys)
    project_id = kit_project(free, "Local")
    scene = made_scene(free, project_id, kit)

    rewrite_line(free, project_id, scene, "Everybody expected him back.")

    assert behind(free, project_id) == [(["voice", "subtitles"], False)]


def test_a_script_to_be_written_again_can_ask_for_what_the_scene_does_without(store, keys, kit, kit_catalog):
    platforms = {"kit": {"billing": "free"}, "mock": {"billing": "per_use"}}
    pipeline = Pipeline(store, prices=Prices.parse({**KIT_PRICES, "platforms": platforms}), keys=keys)
    project_id = kit_project(pipeline, "Local")
    scene = made_scene(pipeline, project_id, kit)

    pipeline.set_direction(project_id, scene, "He leaves again")
    assert behind(pipeline, project_id) == [(["script"], False)]

    # The scene has no music, so nothing of it is to be made, but the next script can want some.
    music = next(model for model in pipeline.available_models(ModelType.MUSIC) if model.platform == "mock")
    pipeline.set_model(project_id, "music", music.platform, music.id)
    assert states(pipeline, project_id, scene, "music") == {("music", None): "skipped"}
    assert behind(pipeline, project_id) == [(["script"], True)]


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
