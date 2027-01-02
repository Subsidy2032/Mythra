import base64
import json
import logging
import os
import time
from urllib.parse import quote

import cv2
import numpy as np
import pytest
from conftest import asked_for_a_login, kit_mp3, kit_png, script_dict, wav

from server.clients.payloads import SpeechInput
from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER
from server.production import speaker_faces
from server.production.pipeline import VOICE_SAMPLE_LINE
from server.production.target import Action, Target

SCENE_1 = "/projects/test-movie/scenes/1"
# For a body with a number json= won't write (Infinity), sent as content.
JSON = {"Content-Type": "application/json"}


def run_job(client, worker, path, **request):
    """Queue a job at path (POST) and run it, checking it succeeded."""
    job = client.post(path, **request).json()
    worker.run_once()
    assert client.get(f"/jobs/{job['id']}").json()["status"] == "succeeded"


def make_references(client, worker, project_id, scene_path):
    """Queue and run a job for each reference image the scene's outputs wait for, as "Make the reference images"
    does: a scene run doesn't make them."""
    waited = {
        (each["target"]["asset_kind"], each["target"]["asset_id"], each["target"]["image"]): None
        for status in client.get(scene_path + "/status").json()
        for each in status["waits_for"]
        if each["target"]["asset_kind"]
    }
    for kind, asset_id, image in waited:
        params = {} if image is None else {"image": image}
        run_job(client, worker, f"/projects/{project_id}/assets/{kind}/{asset_id}/jobs", params=params)


@pytest.fixture
def produced(client, project_id, worker):
    """Scene 1 of the test project, fully produced through jobs: a run_all job writes the script and makes what
    doesn't wait for reference images, a job for each image the shots wait for makes it, and run_all jobs make the
    rest, with the dialogue shot's speaker marked after the first of them, so the second makes its lip sync again
    from the mark."""
    assert client.post(f"/projects/{project_id}/scenes", json={}).json() == {"number": 1}
    run_job(client, worker, SCENE_1 + "/jobs", json={"action": "run_all"})
    make_references(client, worker, project_id, SCENE_1)
    for _ in range(2):
        run_job(client, worker, SCENE_1 + "/jobs", json={"action": "run_all"})
        keyframe = client.get(SCENE_1 + "/slots/keyframe", params={"shot": "shot_02"}).json()["selected"]
        marked = client.put(SCENE_1 + "/slots/lipsync/settings", params={"shot": "shot_02"},
                            json={"speaker": {"x": 0.5, "y": 0.4, "keyframe": keyframe}})
        assert marked.status_code == 204
    return 1


# Projects and the bible


def test_project_lifecycle(client, kit_catalog):
    created = client.post("/projects", json={"title": "API Movie", "premise": "A premise", "style": "Noir"})
    assert created.status_code == 201
    assert created.json()["id"] == "api-movie"
    [summary] = client.get("/projects").json()
    assert {key: summary[key] for key in ("id", "title", "premise", "aspect_ratio")} == {
        "id": "api-movie", "title": "API Movie", "premise": "A premise", "aspect_ratio": "16:9",
    }
    assert summary["created_at"]
    assert (summary["workflow"], summary["workflow_name"]) == ("film", "Film")

    updated = client.patch("/projects/api-movie", json={"title": "Better Title"})
    assert (updated.json()["title"], updated.json()["style"], updated.json()["loudness"]) == (
        "Better Title", "Noir", "web"
    )
    assert client.patch("/projects/api-movie", json={"loudness": "ebu_r128"}).json()["loudness"] == "ebu_r128"
    assert client.patch("/projects/api-movie", json={"loudness": "loud"}).status_code == 422
    assert client.get("/projects/api-movie").json()["title"] == "Better Title"

    assert client.delete("/projects/api-movie").status_code == 204
    missing = client.get("/projects/api-movie")
    assert (missing.status_code, missing.json()) == (404, {"detail": "No project 'api-movie'"})


def test_project_requests_are_validated(client, project_id):
    duplicate = client.post("/projects", json={"title": "Test Movie", "premise": "Again"})
    assert (duplicate.status_code, duplicate.json()["detail"]) == (400, "Project 'Test Movie' already exists")
    # It quotes the title of the project that's there, not the one sent.
    alike = client.post("/projects", json={"title": "test movie!", "premise": "Again"})
    assert (alike.status_code, alike.json()["detail"]) == (400, "Project 'Test Movie' already exists")
    assert client.patch(f"/projects/{project_id}", json={"aspect_ratio": "wide"}).status_code == 422
    assert client.patch(f"/projects/{project_id}", json={"titel": "Typo"}).status_code == 422


def test_an_aspect_ratio_is_no_longer_than_a_project_holds(statements, client, project_id):
    project = f"/projects/{project_id}"
    before = client.get(project).json()
    longest, too_long = "12345678:1234567", "12345678:12345678"
    assert (len(longest), len(too_long)) == (16, 17)
    login = asked_for_a_login(statements, client)
    # One character more than projects.aspect_ratio holds would fail where the project is saved.
    statements.clear()
    refused = client.post("/projects", json={"title": "Wide", "premise": "A test.", "aspect_ratio": too_long})
    assert statements == login
    changed = client.patch(project, json={"aspect_ratio": too_long})
    for each in (refused, changed):
        [problem] = each.json()["detail"]
        assert (each.status_code, problem["type"], problem["loc"]) == (422, "string_too_long", ["body", "aspect_ratio"])
        assert "16" in problem["msg"]
    # A suggestion's draft is read as the same type, so it's refused there too, before a model is asked.
    drafted = client.post("/suggestions", json={"field": "title", "draft": {"aspect_ratio": too_long}})
    found = [(each["type"], each["loc"]) for each in drafted.json()["detail"]]
    assert (drafted.status_code, found) == (422, [("string_too_long", ["body", "draft", "aspect_ratio"])])
    # No project was made, and this one is as it was, its version too.
    assert [each["id"] for each in client.get("/projects").json()] == [project_id]
    assert client.get(project).json() == before
    # The longest it holds is saved as before, in a new project and in this one; so are the shapes models make.
    made = client.post("/projects", json={"title": "Wide", "premise": "A test.", "aspect_ratio": longest})
    assert (made.status_code, made.json()["aspect_ratio"]) == (201, longest)
    assert client.get("/projects/wide").json()["aspect_ratio"] == longest
    for ratio in (longest, "9:16", "1:1", "21:9", "16:9"):
        assert client.patch(project, json={"aspect_ratio": ratio}).json()["aspect_ratio"] == ratio
    assert client.post("/projects", json={"title": "Plain", "premise": "A test."}).json()["aspect_ratio"] == "16:9"


def test_titles_and_names_can_be_in_any_script(client):
    project = client.post("/projects", json={"title": "לילה", "premise": "A test."}).json()
    assert (project["id"], project["title"]) == ("project-2642b4", "לילה")
    characters = f"/projects/{project['id']}/characters"
    added = [client.post(characters, json={"name": name, "description": ""}).json() for name in ("דנה", "יוסי")]
    assert [(each["id"], each["name"]) for each in added] == [("character_a1c259", "דנה"), ("character_63330c", "יוסי")]

    again = client.post(characters, json={"name": "דנה", "description": ""})
    assert (again.status_code, again.json()["detail"]) == (400, "Character 'דנה' already exists")
    duplicate = client.post("/projects", json={"title": "לילה", "premise": "Again"})
    assert (duplicate.status_code, duplicate.json()["detail"]) == (400, "Project 'לילה' already exists")

    dana, yossi = (f"/projects/{project['id']}/assets/character/{each['id']}" for each in added)
    upload = client.post(dana + "/takes", files={"file": ("dana.png", kit_png("drawn by hand"), "image/png")})
    assert upload.status_code == 201
    assert client.get(dana + "/file").content == kit_png("drawn by hand")
    assert client.get(yossi).json()["slot"]["takes"] == []
    saved = client.get(f"/projects/{project['id']}").json()
    assert [each["name"] for each in saved["characters"]] == ["דנה", "יוסי"]


def test_another_title_whose_id_is_taken_gets_a_number(client):
    created = [client.post("/projects", json={"title": title, "premise": "A test."}) for title in ("Zoë", "Zoe")]
    assert [(each.status_code, each.json()["id"]) for each in created] == [(201, "zoe"), (201, "zoe-2")]
    assert {each["id"]: each["title"] for each in client.get("/projects").json()} == {"zoe": "Zoë", "zoe-2": "Zoe"}


def test_a_project_is_reached_by_any_id_it_can_have(client, kit_catalog):
    # Every kind of ID the API makes from a title (what a-z and 0-9 can say of it, a number after one that's taken, a
    # hash for another script and for a title too long), and the ends of what an account can choose.
    made = {"Night Signal": "night-signal", "Zoe": "zoe", "Zoë": "zoe-2", "לילה": "project-2642b4",
            "A" * 80: "a" * 57 + "-0f45e8", "b" * 64: "b" * 64}
    for title, project_id in made.items():
        created = client.post("/projects", json={"title": title, "premise": "A test."})
        assert (created.status_code, created.json()["id"]) == (201, project_id), title
    chosen = ("0_a-b", "x", "z" * 64)
    for project_id in chosen:
        created = client.post("/projects", json={"title": "Chosen", "premise": "A test.", "id": project_id})
        assert (created.status_code, created.json()["id"]) == (201, project_id), project_id

    for project_id in (*made.values(), *chosen):
        assert client.get(f"/projects/{project_id}").json()["id"] == project_id
        assert client.get(f"/projects/{project_id}/jobs").json() == []
        assert client.delete(f"/projects/{project_id}").status_code == 204, project_id
    assert client.get("/projects").json() == []


def test_text_that_isnt_an_id_names_no_project_and_isnt_looked_up(client, pipeline, queue, kit_catalog, monkeypatch,
                                                                  caplog):
    caplog.set_level(logging.DEBUG, logger=ROOT_LOGGER)
    longest = "z" * 64
    assert client.post("/projects", json={"title": "Longest", "premise": "A test.", "id": longest}).status_code == 201
    asked = []
    # Whatever a project's routes and their checks first ask the database with its ID.
    def noting(name, ask):
        def asking(*args, **kwargs):
            asked.append(name)
            return ask(*args, **kwargs)

        return asking

    for name in ("project_exists", "project_owner", "load_project"):
        monkeypatch.setattr(pipeline.store, name, noting(name, getattr(pipeline.store, name)))
    monkeypatch.setattr(queue, "ensure_editable", noting("ensure_editable", queue.ensure_editable))

    # A capital, a space, a dot, a first character that's no letter or digit, a letter that isn't a-z, a line break
    # at the end, a NUL (which the database can't be asked for), and one character more than the project's 64.
    not_ids = ("Night-Signal", "night signal", "night.signal", "-night", "_night", "nıght", "night\n", "\x00",
               "night\x00", longest + "z")
    for text in not_ids:
        # The rule is the one a new project's "id" is held to.
        chosen = client.post("/projects", json={"title": "Another", "premise": "A test.", "id": text})
        assert chosen.status_code == 422, text
    caplog.clear()
    for text in not_ids:
        path = f"/projects/{quote(text, safe='')}"
        gone = (404, {"detail": f"No project {text!r}"})
        # Whatever else is wrong with the request: PATCH has a field the route doesn't take.
        for method, rest, body in (("GET", "", None), ("GET", "/jobs", None), ("PATCH", "", {"titel": "Typo"}),
                                   ("DELETE", "", None)):
            response = client.request(method, path + rest, json=body)
            assert (response.status_code, response.json()) == gone, (method, rest, text)
    # The answer says a NUL as Python writes it, in four characters.
    assert client.get("/projects/night%00").content == b'{"detail":"No project \'night\\\\x00\'"}'
    assert asked == []
    # Nothing was written to the log, so none of the text is there.
    assert caplog.records == []
    # Only a body that can't be read at all is answered before the project (FastAPI reads it before any check), and
    # then nothing is looked up either.
    unread = client.patch("/projects/%00", content=b"{", headers={"Content-Type": "application/json"})
    assert (unread.status_code, unread.json()["detail"][0]["type"]) == (422, "json_invalid")
    assert asked == []
    # The field that isn't taken is a 422 in a project that's there. Those two are written to the log.
    assert client.patch(f"/projects/{longest}", json={"titel": "Typo"}).status_code == 422
    assert [record.getMessage() for record in caplog.records] == ["request refused", "request refused"]
    asked.clear()

    # An ID that a project can have, and none has, is looked up.
    missing = client.get("/projects/night-signal")
    assert (missing.status_code, missing.json()) == (404, {"detail": "No project 'night-signal'"})
    assert asked == ["project_exists"]


def test_bible_editing(client, pipeline, project_id):
    hero = client.post(f"/projects/{project_id}/characters", json={"name": "Hero", "description": "Tired"})
    assert (hero.status_code, hero.json()["id"]) == (201, "hero")
    renamed = client.patch(f"/projects/{project_id}/characters/hero", json={"name": "The Hero"})
    assert renamed.json() == {"id": "hero", "name": "The Hero", "description": "Tired", "voices": {},
                              "voice_sample": None, "extra_images": [], "seed": None}
    hero_voice = client.put(f"/projects/{project_id}/characters/hero/voices/kit", json={"voice_id": "deep"})
    assert hero_voice.status_code == 204
    assert client.put(f"/projects/{project_id}/narrator/voices/kit", json={"voice_id": "calm"}).status_code == 204
    town = client.post(f"/projects/{project_id}/locations", json={"name": "Town", "description": "Dusty"})
    assert town.status_code == 201
    assert client.patch(f"/projects/{project_id}/locations/town", json={"description": "Dustier"}).status_code == 200

    project = pipeline.load_project(project_id)
    assert project.character("hero").voices == {"kit": "deep"}
    assert project.narrator_voices == {"kit": "calm"}
    assert project.location("town").description == "Dustier"
    missing = client.patch(f"/projects/{project_id}/characters/nobody", json={"name": "X"})
    assert (missing.status_code, missing.json()["detail"]) == (404, "No character 'nobody'")

    assert client.post(f"/projects/{project_id}/props", json={"name": "Can", "description": ""}).status_code == 201
    for path in ("characters/hero", "locations/town", "props/can"):
        assert client.delete(f"/projects/{project_id}/{path}").status_code == 204
        assert client.delete(f"/projects/{project_id}/{path}").status_code == 404
    project = pipeline.load_project(project_id)
    assert (project.characters, project.locations, project.props) == ([], [], [])


def test_choosing_models(client, pipeline, project_id):
    assert client.put(f"/projects/{project_id}/models/video", json={"platform": "kit",
                                                                    "model_id": "kit-video-basic"}).status_code == 204
    assert pipeline.load_project(project_id).model_choices["video"].model_id == "kit-video-basic"

    wrong_type = client.put(f"/projects/{project_id}/models/video", json={"platform": "kit", "model_id": "kit-text"})
    assert (wrong_type.status_code, wrong_type.json()["detail"]) == (400, "video needs a video model, not text")
    unknown = client.put(f"/projects/{project_id}/models/video", json={"platform": "kit", "model_id": "nope"})
    assert unknown.status_code == 404


def test_creating_a_project_with_chosen_models(client, pipeline, kit_catalog):
    models = {"speech": {"platform": "kit", "model_id": "kit-speech"}}
    created = client.post("/projects", json={"title": "Voiced", "premise": "Talk", "models": models})

    assert created.status_code == 201
    assert pipeline.load_project("voiced").model_choices["voice"].model_id == "kit-speech"
    wrong = client.post("/projects", json={"title": "Wrong", "premise": "x",
                                           "models": {"speech": {"platform": "kit", "model_id": "kit-text"}}})
    assert (wrong.status_code, wrong.json()["detail"]) == (400, "The speech model needs a speech model, not text")
    assert client.post("/projects", json={"title": "Odd", "premise": "x", "models": {"smell": {}}}).status_code == 422


def test_workflows(client):
    workflows = client.get("/workflows").json()
    assert [workflow["id"] for workflow in workflows] == ["film", "commercial", "clip"]
    film = workflows[0]
    assert film["names"] == {"project": "film", "projects": "films", "scene": "scene", "scenes": "scenes"}
    lines = next(choice for choice in film["choices"] if choice["id"] == "lines")
    assert (lines["default"], [option["id"] for option in lines["options"]]) == ("voice", ["voice", "video"])

    resolved = client.get("/workflows/film/resolved", params={"lines": "video", "effects": "video"}).json()
    assert resolved["choices"] == {
        "lines": "video", "effects": "video", "ambience": "separate", "narration": "yes", "keyframes": "always",
        "staging": "script",
    }
    assert "voice" not in resolved["steps"] and "sound_effect" not in resolved["steps"]
    assert resolved["sounds"] == {"line": "video", "effect": "video", "ambience": "ambience", "music": "music"}
    assert (resolved["picture"], resolved["speaking_step"]) == ("video", "video")
    assert resolved["model_types"] == ["text", "image", "video", "music", "sound"]
    assert client.get("/workflows/nothing/resolved").status_code == 400


def test_a_projects_workflow(client, pipeline, kit_catalog):
    created = client.post("/projects", json={
        "title": "Spots", "premise": "Ads", "workflow": "clip", "workflow_choices": {"sound": "video"},
    })
    assert created.status_code == 201
    assert (created.json()["workflow"], created.json()["workflow_choices"]) == (
        "clip", {"sound": "video", "keyframes": "always", "staging": "script"},
    )
    workflow = client.get("/projects/spots/workflow").json()
    assert (workflow["names"]["scene"], workflow["steps"]) == (
        "clip", ["script", "reference_image", "keyframe", "end_frame", "video", "subtitles", "assembly"],
    )

    changed = client.put("/projects/spots/workflow", json={"workflow": "film", "choices": {"lines": "video"}})
    assert (changed.status_code, changed.json()["id"], changed.json()["choices"]["lines"]) == (200, "film", "video")
    wrong = client.put("/projects/spots/workflow", json={"workflow": "film", "choices": {"lines": "mime"}})
    assert (wrong.status_code, wrong.json()["detail"]) == (
        400, "Spoken lines has no option 'mime'; its options are voice, video",
    )


def test_model_catalog(client, kit_catalog):
    videos = client.get("/models", params={"type": "video"}).json()
    assert {"kit-video", "kit-video-basic"} <= {model["id"] for model in videos}
    assert {model["type"] for model in videos} == {"video"}
    kit_video = next(model for model in videos if model["id"] == "kit-video")
    assert (kit_video["clip_seconds"], kit_video["supports_first_frame"]) == ([4, 8], True)
    speech = {model["id"]: model["default_voice"] for model in client.get("/models?type=speech").json()}
    assert (speech["kit-speech"], speech["kit-quiet-speech"]) == ("kit-voice", None)
    assert kit_video["default_voice"] is None
    # Its lines can be said in its platform's voices; the basic one's can't.
    assert {model["id"]: model["has_voices"] for model in videos if model["platform"] == "kit"} == {
        "kit-video": True, "kit-video-basic": False, "kit-video-unknown": False,
    }
    # Every kit model has a client.
    assert not {model["platform"] for model in client.get("/models/unavailable").json()} & {"kit", "kit-quiet"}


def test_project_rules(client):
    rules = client.get("/project-rules").json()
    assert (rules["max_seed"], rules["max_document_chars"], rules["max_track_bytes"]) == (2**31 - 1, 20_000, 30 << 20)
    assert rules["max_change_chars"] == 2000
    # How long a deleted scene can be restored.
    assert rules["trash_days"] == 30
    assert rules["staging"] == {"min_fov": 5, "max_fov": 120, "max_placed": 60, "max_text": 1000, "max_shapes": 400,
                                "max_shape_name": 120, "new_shape": {"size": [0.5, 0.5, 0.75], "colour": "#9a8f80"},
                                "max_length": 1000, "max_look": 1000, "sign_brightness": [0xDD / 255, 1]}
    assert ".flac" in rules["audio_extensions"]
    assert rules["upload_extensions"] == {
        "image": [".png", ".jpg", ".jpeg", ".webp"], "audio": rules["audio_extensions"],
        "video": [".mp4", ".m4v", ".mov", ".3gp", ".webm", ".mkv"], "captions": [".vtt"],
    }
    assert (rules["max_upload_bytes"], rules["max_caption_bytes"], rules["max_sound_seconds"]) == (
        150 << 20, 2 << 20, 60 * 60,
    )
    assert rules["model_types"] == [model_type.value for model_type in ModelType]
    assert rules["model_steps"]["reference_image"] == rules["model_steps"]["keyframe"] == "image"
    assert (rules["model_steps"]["sound_effect"], rules["model_steps"]["ambience"]) == ("sound", "sound")
    # Steps without a model, such as subtitles, aren't there.
    assert "subtitles" not in rules["model_steps"]
    assert set(rules["model_steps"].values()) <= set(rules["model_types"])
    assert rules["track_kinds"][1] == {
        "kind": "effect",
        "label": "Sound effect",
        "phrase": "a sound effect",
        "model_type": "sound",
        "default_seconds": 3,
        "example_name": "The whisper",
        "example_description": "A dry, rasping whisper that seems to come from right behind you",
    }
    assert [kind["kind"] for kind in rules["track_kinds"]] == ["music", "effect", "ambience"]
    assert rules["loudness_standards"][0] == {"name": "web", "label": "Web and social", "lufs": -14, "true_peak_db": -1}
    assert [standard["name"] for standard in rules["loudness_standards"]] == ["web", "ebu_r128", "atsc_a85"]
    assert rules["states"] == [
        {"name": "pending", "label": "Not made yet"},
        {"name": "done", "label": "Done"},
        {"name": "skipped", "label": "Not needed"},
        {"name": "failed", "label": "Failed"},
        {"name": "stale", "label": "Out of date"},
    ]


def test_project_rules_steps(client):
    steps = client.get("/project-rules").json()["steps"]
    # Every step, the default workflow's first, in its order.
    assert [step["name"] for step in steps] == [
        "script", "reference_image", "voice", "set", "staging", "plate", "keyframe", "end_frame", "video", "lipsync",
        "sound_effect", "ambience", "music", "subtitles", "assembly", "film_subtitles", "film",
    ]
    by_name = {step["name"]: step for step in steps}
    assert by_name["sound_effect"] == {
        "name": "sound_effect",
        "label": "Sound effects",
        "scope": "effect",
        "model_type": "sound",
        "media": "audio",
        "uploadable": True,
        "changeable": False,
        "croppable": False,
        "settings": [],
        "frame": None,
        "from_picture": False,
    }
    # What a scene run without the videos leaves out.
    assert [step["name"] for step in steps if step["from_picture"]] == [
        "video", "lipsync", "subtitles", "assembly", "film_subtitles", "film",
    ]
    assert {step["name"]: step["settings"] for step in steps if step["settings"]} == {
        "set": ["needed"], "staging": ["needed"], "keyframe": ["crop"], "lipsync": ["speaker", "needed"],
    }
    # Images and videos can be changed by describing the change, and so can a set and a staging, by the text model.
    changeable = [step["name"] for step in steps if step["changeable"]]
    assert changeable == ["reference_image", "set", "staging", "plate", "keyframe", "end_frame", "video"]
    # A shot's stills can be cropped into new takes.
    assert [step["name"] for step in steps if step["croppable"]] == ["keyframe", "end_frame"]
    frames = {step["name"]: step["frame"] for step in steps if step["frame"]}
    assert frames == {"keyframe": "first", "end_frame": "last"}
    assert [by_name[name]["media"] for name in ("script", "keyframe", "video", "subtitles")] == [
        "script", "image", "video", "captions",
    ]
    # The script is edited, not uploaded; subtitles are made without a model.
    assert (by_name["script"]["uploadable"], by_name["subtitles"]["model_type"]) == (False, None)
    assert by_name["reference_image"]["scope"] == "asset"


def test_speech_model_voices(client, kit_catalog):
    voices = client.get("/models/kit/kit-speech/voices").json()
    assert [(voice["id"], voice["is_default"]) for voice in voices] == [
        ("kit-voice", True), ("kit-deep", False), ("kit-bright", False),
    ]
    assert voices[1] == {"id": "kit-deep", "name": "Deep", "description": "A low older voice",
                         "sample_url": "https://voices.example/kit-deep.mp3", "is_default": False}
    # A platform without a default voice.
    assert client.get("/models/kit-quiet/kit-quiet-speech/voices").json()[0]["is_default"] is False

    not_speech = client.get("/models/kit/kit-text/voices")
    assert not_speech.status_code == 400
    assert not_speech.json()["detail"] == "kit/kit-text speaks in no voices of its own to choose from"
    assert client.get("/models/kit/nope/voices").status_code == 404
    assert client.get("/models/nowhere/kit-speech/voices").status_code == 404


def test_voice_sample(client, kit_catalog, kit):
    sample = client.post("/models/kit/kit-speech/voices/kit-deep/sample").json()

    assert base64.b64decode(sample["audio_base64"]) == kit_mp3(f"speech: {VOICE_SAMPLE_LINE}", 3.0)
    assert sample["duration_seconds"] == 3.0
    assert kit.calls_of(ModelType.SPEECH) == [SpeechInput(VOICE_SAMPLE_LINE, "kit-deep")]

    unknown = client.post("/models/kit/kit-speech/voices/nobody/sample")
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "kit/kit-speech has no voice 'nobody'"
    not_speech = client.post("/models/kit/kit-text/voices/kit-deep/sample")
    assert not_speech.status_code == 400
    assert not_speech.json()["detail"] == "A voice sample needs a speech model, not text"
    assert client.post("/models/kit/nope/voices/kit-deep/sample").status_code == 404
    assert len(kit.calls_of(ModelType.SPEECH)) == 1


# Scenes, running and status


def test_producing_a_scene_through_a_job(client, pipeline, project_id, produced):
    job = min(client.get(f"/projects/{project_id}/jobs").json(), key=lambda each: each["id"])
    assert (job["kind"], job["progress"][0]) == ("run_all", {"step": "script", "scene": 1})

    statuses = client.get(SCENE_1 + "/status").json()
    assert {status["state"] for status in statuses} <= {"done", "skipped"}
    voice = next(s for s in statuses if s["step"] == "voice" and s["target"]["shot"] == "shot_02")
    assert voice == {"step": "voice", "state": "done", "ready": True, "takes": 1, "selected": 1, "message": None,
                     "seed": None, "seed_from": None, "needs": None, "refusal": None, "settings": {},
                     "waits_for": [], "remade_after": [], "other_model": None, "made_from": ["script"],
                     "made_before": [], "failed_again": False, "run_changes": None,
                     "target": {"scene": 1, "shot": "shot_02", "effect": None, "asset_kind": None, "asset_id": None,
                                "image": None}}
    assert client.get(SCENE_1 + "/next").json() == []

    video = client.get(SCENE_1 + "/slots/video/file", params={"shot": "shot_01"})
    assert video.status_code == 200
    assert video.content == pipeline.read_take(project_id, 1, "video", shot="shot_01")
    assert client.get(SCENE_1).json()["number"] == 1
    states = {}
    for row in client.get(SCENE_1 + "/status").json():
        states[row["state"]] = states.get(row["state"], 0) + 1
    assert client.get(f"/projects/{project_id}/scenes").json() == [
        {"number": 1, "direction": None, "summary": "The hero arrives in town.", "shots": 2, "cover_shot": "shot_01",
         "states": states, "script": {"take": 1, "state": "done", "rules": []},
         "video_behind": [], "update_can_cost": False},
    ]
    assert set(states) == {"done", "skipped"}


def test_status_says_which_reference_images_an_output_waits_for(client, project_id, worker):
    client.post(f"/projects/{project_id}/scenes", json={})
    run_job(client, worker, SCENE_1 + "/jobs", json={"action": "run_all"})

    statuses = client.get(SCENE_1 + "/status").json()
    keyframe = next(s for s in statuses if s["step"] == "keyframe" and s["target"]["shot"] == "shot_02")
    assert (keyframe["state"], keyframe["ready"]) == ("pending", False)
    assert sorted((each["step"], each["target"]["asset_kind"], each["target"]["asset_id"])
                  for each in keyframe["waits_for"]) == [("reference_image", "character", "hero"),
                                                         ("reference_image", "location", "town")]


def test_scene_summaries_before_a_script(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={"direction": "At dawn"})
    [scene] = client.get(f"/projects/{project_id}/scenes").json()
    assert (scene["direction"], scene["summary"], scene["shots"], scene["cover_shot"]) == ("At dawn", None, 0, None)
    assert scene["script"] is None
    assert (scene["video_behind"], scene["update_can_cost"]) == (None, False)
    assert scene["states"]["pending"] >= 1
    assert client.get("/projects/nope/scenes").status_code == 404


def test_numbering_before_and_after_a_script(client, project_id, worker):
    numbering = f"/projects/{project_id}/numbering"
    client.post(f"/projects/{project_id}/scenes", json={"direction": "At dawn"})
    assert client.get(numbering).json() == [{"number": 1, "shots": []}]
    client.post(SCENE_1 + "/jobs", json={"step": "script"})
    worker.run_once()
    assert client.get(numbering).json() == [
        {"number": 1, "shots": [{"id": "shot_01", "effects": []}, {"id": "shot_02", "effects": []}]},
    ]
    assert client.get("/projects/nope/numbering").status_code == 404


def test_queuing_runs_for_one_step(client, project_id, worker):
    client.post(f"/projects/{project_id}/scenes", json={"direction": "At dawn"})
    script = client.post(SCENE_1 + "/jobs", json={"step": "script"})
    assert (script.status_code, script.json()["status"]) == (202, "queued")
    voice = client.post(SCENE_1 + "/jobs", json={"step": "voice", "shot": "shot_02"}).json()
    worker.run_once()
    worker.run_once()

    assert client.get(f"/jobs/{voice['id']}").json()["progress"] == [{"step": "voice", "scene": 1, "shot": "shot_02"}]
    redo = client.post(SCENE_1 + "/jobs", json={"action": "redo", "step": "script"}).json()
    worker.run_once()
    assert client.get(f"/jobs/{redo['id']}").json()["status"] == "succeeded"
    assert client.get(SCENE_1 + "/slots/script").json()["selected"] == 2


def test_queuing_checks_arguments(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    unknown = client.post(SCENE_1 + "/jobs", json={"step": "nope"})
    assert unknown.status_code == 400
    assert unknown.json()["detail"].startswith("Unknown step 'nope'")
    assert client.post(SCENE_1 + "/jobs", json={"action": "jump"}).status_code == 422
    assert client.post(f"/projects/{project_id}/scenes/9/jobs", json={"action": "run_all"}).status_code == 404


def test_queuing_a_run_without_the_videos(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    without = ["assembly", "film", "film_subtitles", "lipsync", "subtitles", "video"]

    job = client.post(SCENE_1 + "/jobs", json={"action": "run_all", "without_picture": True})

    assert (job.status_code, job.json()["kind"], job.json()["without"]) == (202, "run_all", without)
    assert client.get(f"/jobs/{job.json()['id']}").json()["without"] == without
    plain = client.post(SCENE_1 + "/jobs", json={"action": "run_all"}).json()
    assert client.get(f"/jobs/{plain['id']}").json()["without"] == []
    # A run of one step says what it makes itself.
    voice = client.post(SCENE_1 + "/jobs", json={"step": "voice", "without_picture": True})
    assert (voice.status_code, voice.json()["detail"]) == (
        400, "Only a run of everything (run_all) can leave out the shots' picture",
    )


def test_a_runs_shot_and_effect_are_ids(statements, client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    login = asked_for_a_login(statements, client)
    longest = "a" * 64
    # One character more than an ID has would fail where the job is saved, and a capital, a space, a dash in front
    # or nothing at all is no shot's ID in any script. Each is refused where it is, before the database is asked for
    # more than the project.
    for field, rest in (("shot", {"step": "voice"}), ("effect", {"step": "sound_effect", "shot": "shot_01"})):
        for problem, written in (
            ("string_too_long", (longest + "a",)),
            ("string_pattern_mismatch", ("Shot_01", "shot 01", "-shot", "")),
        ):
            for text in written:
                statements.clear()
                refused = client.post(SCENE_1 + "/jobs", json={**rest, field: text})
                assert refused.status_code == 422, (field, text)
                found = [(each["type"], each["loc"]) for each in refused.json()["detail"]]
                assert found == [(problem, ["body", field])], (field, text)
                assert statements[:-1] == login and "FROM projects" in statements[-1], (field, text)
    too_long = client.post(SCENE_1 + "/jobs", json={"step": "voice", "shot": longest + "a"})
    assert "64" in too_long.json()["detail"][0]["msg"]
    assert client.get(f"/projects/{project_id}/jobs").json() == []
    # An ID as long as one can be is queued as before; whether the script has it is found when the job runs.
    shot = client.post(SCENE_1 + "/jobs", json={"step": "voice", "shot": longest})
    assert (shot.status_code, shot.json()["status"], shot.json()["shot"]) == (202, "queued", longest)
    effect = client.post(SCENE_1 + "/jobs", json={"step": "sound_effect", "shot": "shot_01", "effect": longest})
    assert (effect.status_code, effect.json()["effect"]) == (202, longest)


def test_scene_direction_and_deletion(client, pipeline, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    assert client.put(SCENE_1 + "/direction", json={"direction": "Rain"}).status_code == 204
    assert pipeline.load_scene(project_id, 1).direction == "Rain"
    assert client.put(SCENE_1 + "/direction", json={"direction": None}).status_code == 204
    assert pipeline.load_scene(project_id, 1).direction is None

    assert client.delete(SCENE_1).status_code == 204
    assert client.get(SCENE_1).status_code == 404
    assert client.delete(SCENE_1).status_code == 404


def test_scene_target_length_and_planned_length(client, pipeline, project_id):
    assert client.post(f"/projects/{project_id}/scenes", json={"target_seconds": 20}).status_code == 201
    assert client.get(SCENE_1).json()["target_seconds"] == 20
    assert client.get(SCENE_1 + "/length").status_code == 409

    client.post(SCENE_1 + "/jobs", json={"step": "script"})
    pipeline.run(project_id, 1, "script")
    # The kit script's shots plan no seconds, so each gets the kit video model's shortest clip.
    assert client.get(SCENE_1 + "/length").json() == {
        "seconds": 8, "target_seconds": 20, "shots": {"shot_01": 4, "shot_02": 4},
    }

    assert client.put(SCENE_1 + "/target-length", json={"target_seconds": 30}).status_code == 204
    assert pipeline.load_scene(project_id, 1).target_seconds == 30
    assert client.put(SCENE_1 + "/target-length", json={"target_seconds": None}).status_code == 204
    assert pipeline.load_scene(project_id, 1).target_seconds is None
    assert client.put(SCENE_1 + "/target-length", json={"target_seconds": 0}).status_code == 422
    assert client.post(f"/projects/{project_id}/scenes", json={"target_seconds": -5}).status_code == 422


def test_transitions(client, pipeline, project_id, produced):
    edges = {"opening": {"fade_seconds": 0.5, "black_seconds": 1}, "ending": {"fade_seconds": 1, "black_seconds": 0}}
    assert client.put(SCENE_1 + "/edges", json=edges).status_code == 204
    assert client.put(SCENE_1 + "/cuts/shot_02", json={"kind": "dissolve", "seconds": 1}).status_code == 204
    editing = client.get(SCENE_1).json()["editing"]
    assert {key: editing[key] for key in ("opening", "ending", "cuts")} == {
        **edges, "cuts": {"shot_02": {"kind": "dissolve", "seconds": 1}},
    }
    assert client.get(SCENE_1 + "/length").json()["seconds"] == 8
    stale = {row["step"] for row in client.get(SCENE_1 + "/status").json() if row["state"] == "stale"}
    assert stale == {"subtitles", "assembly"}

    first = client.put(SCENE_1 + "/cuts/shot_01", json={"kind": "dissolve", "seconds": 1})
    assert (first.status_code, first.json()["detail"]) == (
        400, "Shot 1 is the scene's first shot, so no shot comes before it; its fade in is the scene's"
    )
    assert client.put(SCENE_1 + "/cuts/shot_09", json={"kind": "dissolve"}).status_code == 404
    assert client.put(SCENE_1 + "/cuts/shot_02", json={"kind": "wipe"}).status_code == 422
    assert client.put(SCENE_1 + "/cuts/shot_02", json={"kind": "dissolve", "seconds": 9}).status_code == 422
    assert client.put(SCENE_1 + "/edges", json={**edges, "ending": {"black_seconds": -1}}).status_code == 422
    rules = client.get("/project-rules").json()
    assert (rules["max_transition_seconds"], rules["max_black_seconds"]) == (3, 5)


def test_editing_a_scene(client, pipeline, project_id, produced):
    timeline = client.get(SCENE_1 + "/timeline").json()
    assert (timeline["seconds"], timeline["problems"]) == (8, [])
    first, second = timeline["shots"]
    assert first == {
        "id": "shot_01", "start": 0, "seconds": 4, "clip_seconds": 4, "trim_start": 0, "trim_end": 0, "cut": None,
        "picture_step": "video", "picture_take": 1, "video_take": 1,
        "line": {"start": 0, "planned_start": 0, "take": 1, "seconds": 3, "gain_db": 0, "lip_synced": False,
                 "in_picture": False, "planned_seconds": None},
        "effects": [], "sound": None,
    }
    assert (second["picture_step"], second["cut"], second["line"]["lip_synced"]) == (
        "lipsync", {"kind": "cut", "seconds": 0.5}, True
    )
    assert (timeline["music"], timeline["ambience"]) == (None, None)

    editing = {
        **timeline["editing"],
        "shots": {"shot_01": {"1": {"trim_end_seconds": 0.5, "line_start_seconds": 0.25, "line_gain_db": -3}}},
        "cuts": {"shot_02": {"kind": "fade_black", "seconds": 1}},
    }
    saved = client.put(SCENE_1 + "/editing", json={"editing": editing})
    assert saved.status_code == 204
    scene = client.get(SCENE_1).json()
    # By shot, then by the video take the edit belongs to; the script's plan stays as it is.
    assert scene["editing"]["shots"] == {"shot_01": {"1": {
        "trim_start_seconds": 0, "trim_end_seconds": 0.5, "line_start_seconds": 0.25, "line_gain_db": -3,
        "sound_gain_db": 0, "effects": {}, "line_heard": None, "effects_heard": {}, "effects_removed": [],
    }}}
    assert client.get(SCENE_1 + "/script").json()["shots"][0]["line_start_seconds"] == 0
    assert client.get(SCENE_1 + "/timeline").json()["shots"][0]["line"]["start"] == 0.25
    assert client.get(SCENE_1 + "/length").json() == {
        "seconds": 7.5, "target_seconds": None, "shots": {"shot_01": 4, "shot_02": 4},
    }
    stale = {row["step"] for row in client.get(SCENE_1 + "/status").json() if row["state"] == "stale"}
    assert stale == {"subtitles", "assembly"}

    refused = client.put(SCENE_1 + "/editing", json={
        "editing": {**editing, "shots": {"shot_01": {"1": {"trim_end_seconds": 2}}}},
    })
    assert (refused.status_code, refused.json()["detail"]) == (
        400, "Shot 1's line ends 3.0s into its 4s clip, and 2s is trimmed off its end; trim less, or move the line"
    )
    assert client.get(SCENE_1).json()["editing"] == scene["editing"]
    negative = {"editing": {**editing, "shots": {"shot_01": {"1": {"line_start_seconds": -1}}}}}
    assert client.put(SCENE_1 + "/editing", json=negative).status_code == 422
    too_loud = {**editing, "music": {"gain_db": 40}}
    assert client.put(SCENE_1 + "/editing", json={"editing": too_loud}).status_code == 422

    # Where the music plays has no upper limit, and takes a number that is one.
    music = {"start_seconds": 1, "end_seconds": 6, "offset_seconds": 2.5}
    assert client.put(SCENE_1 + "/editing", json={"editing": {**editing, "music": music}}).status_code == 204
    scene = client.get(SCENE_1).json()
    assert scene["editing"]["music"] == {**music, "fade_in_seconds": None, "fade_out_seconds": None, "gain_db": 0}
    for field in music:
        # Python reads Infinity as a number, and what's saved for a scene can't hold it.
        endless = json.dumps({"editing": {**editing, "music": {**music, field: float("inf")}}})
        refused = client.put(SCENE_1 + "/editing", content=endless, headers=JSON)
        assert (refused.status_code, [(each["type"], each["loc"]) for each in refused.json()["detail"]]) == (
            422, [("finite_number", ["body", "editing", "music", field])])
        assert client.get(SCENE_1).json()["editing"] == scene["editing"]

    rules = client.get("/project-rules").json()
    assert (rules["min_shot_seconds"], rules["min_gain_db"], rules["max_gain_db"]) == (0.5, -40, 12)
    assert rules["min_effect_seconds"] == 0.1
    assert (rules["max_bed_fade_seconds"], rules["bed_fade_seconds"]) == (10, 1)
    assert rules["mix"] == {
        "voice_db": 0, "clip_db": 0, "effect_db": -3, "music_db": -12, "ambience_db": -20, "duck_db": -10,
        "duck_ramp_seconds": 0.25, "edge_fade_seconds": 0.02, "loop_crossfade_seconds": 0.5,
    }


def test_a_scene_without_a_script_has_no_timeline(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    response = client.get(SCENE_1 + "/timeline")
    assert (response.status_code, response.json()["detail"]) == (409, "Scene 1 has no script yet")


def test_script_before_it_exists_is_a_conflict(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    response = client.get(SCENE_1 + "/script")
    assert (response.status_code, response.json()["detail"]) == (409, "Scene 1 has no script yet")


# Editing and takes


def test_editing_the_script(client, project_id, produced):
    script = client.get(SCENE_1 + "/script").json()
    script["shots"][0]["visual"] = "The town at dusk"

    assert client.put(SCENE_1 + "/script", json=script).status_code == 204

    slot = client.get(SCENE_1 + "/slots/script").json()
    assert (len(slot["takes"]), slot["selected"], slot["takes"][1]["source"]) == (2, 2, "edited")
    keyframe = client.get(SCENE_1 + "/status").json()
    stale = {s["target"]["shot"] for s in keyframe if s["step"] == "keyframe" and s["state"] == "stale"}
    assert stale == {"shot_01"}

    assert client.put(SCENE_1 + "/script", json={**script_dict(), "extra": 1}).status_code == 422


def test_selecting_and_accepting_takes(client, project_id, produced, worker):
    client.post(SCENE_1 + "/jobs", json={"action": "redo", "step": "keyframe", "shot": "shot_01"})
    worker.run_once()

    assert client.put(SCENE_1 + "/slots/keyframe/selected", params={"shot": "shot_01"},
                      json={"take": 1}).status_code == 204
    assert client.get(SCENE_1 + "/slots/keyframe", params={"shot": "shot_01"}).json()["selected"] == 1
    missing = client.put(SCENE_1 + "/slots/keyframe/selected", params={"shot": "shot_01"}, json={"take": 9})
    assert (missing.status_code, missing.json()["detail"]) == (404, "No take 9")

    client.put(SCENE_1 + "/direction", json={"direction": "Make it rain"})
    assert client.get(SCENE_1 + "/status").json()[0]["state"] == "stale"
    assert client.post(SCENE_1 + "/slots/script/accept").status_code == 204
    assert client.get(SCENE_1 + "/status").json()[0]["state"] == "done"


def test_cropping_a_take(client, project_id, produced):
    picture = cv2.imencode(".png", np.zeros((720, 1280, 3), np.uint8))[1].tobytes()
    client.post(SCENE_1 + "/slots/keyframe/takes", params={"shot": "shot_01"},
                files={"file": ("frame.png", picture, "image/png")})

    crop = {"x": 0.25, "y": 0.25, "width": 0.5}
    cropped = client.post(SCENE_1 + "/slots/keyframe/crops", params={"shot": "shot_01"}, json={"take": 2, "crop": crop})
    assert cropped.status_code == 201
    new = cropped.json()["takes"][-1]
    assert (cropped.json()["selected"], new["source"], new["inputs"]) == (
        3, "cropped", [{"output": "keyframe/shot_01", "take": 2}],
    )

    voice = client.post(SCENE_1 + "/slots/voice/crops", params={"shot": "shot_02"}, json={"take": 1, "crop": crop})
    assert voice.status_code == 400
    missing = client.post(SCENE_1 + "/slots/keyframe/crops", params={"shot": "shot_01"}, json={"take": 9, "crop": crop})
    assert missing.status_code == 404
    past_the_edge = {"x": 0.75, "y": 0, "width": 0.5}
    refused = client.post(SCENE_1 + "/slots/keyframe/crops", params={"shot": "shot_01"},
                          json={"take": 2, "crop": past_the_edge})
    assert refused.status_code == 422


def test_uploading_takes(client, project_id, produced):
    upload = client.post(SCENE_1 + "/slots/keyframe/takes", params={"shot": "shot_01"},
                         files={"file": ("frame.png", kit_png("my own frame"), "image/png")})
    assert upload.status_code == 201
    assert (upload.json()["selected"], upload.json()["takes"][-1]["source"]) == (2, "uploaded")
    download = client.get(SCENE_1 + "/slots/keyframe/file", params={"shot": "shot_01"})
    assert download.content == kit_png("my own frame")
    first_take = client.get(SCENE_1 + "/slots/keyframe/file", params={"shot": "shot_01", "take": 1})
    assert first_take.content != kit_png("my own frame")
    not_a_picture = client.post(SCENE_1 + "/slots/keyframe/takes", params={"shot": "shot_01"},
                                files={"file": ("frame.png", b"my own frame", "image/png")})
    assert (not_a_picture.status_code, not_a_picture.json()["detail"]) == (
        400, "A picture has to be a PNG, JPEG or WebP image",
    )

    # Without a duration, it's read from the file.
    read = client.post(SCENE_1 + "/slots/voice/takes", params={"shot": "shot_02"},
                       files={"file": ("line.wav", wav(1.5), "audio/wav")})
    assert read.json()["takes"][-1]["duration_seconds"] == 1.5
    not_audio = client.post(SCENE_1 + "/slots/voice/takes", params={"shot": "shot_02"},
                            files={"file": ("line.mp3", b"audio", "audio/mpeg")})
    assert not_audio.status_code == 400
    assert not_audio.json()["detail"] == "The file isn't MP3, WAV, M4A, Ogg or FLAC audio"
    voice = client.post(SCENE_1 + "/slots/voice/takes", params={"shot": "shot_02"}, data={"duration_seconds": "2.5"},
                        files={"file": ("line.mp3", kit_mp3("line", 2.0), "audio/mpeg")})
    assert voice.json()["takes"][-1]["duration_seconds"] == 2.5


def test_changing_a_take_by_describing_the_change(client, project_id, produced, worker):
    keyframe = {"shot": "shot_02"}
    dependents = client.get(SCENE_1 + "/slots/keyframe/dependents", params=keyframe).json()
    assert [(row["step"], row["target"]["shot"]) for row in dependents] == [
        ("video", "shot_02"), ("lipsync", "shot_02"), ("subtitles", None), ("assembly", None),
    ]
    # The keyframe has one take, so no other take of it keeps them.
    assert all(row["kept_by"] == [] for row in dependents)
    offered = client.get(SCENE_1 + "/slots/keyframe/change-references", params=keyframe).json()
    hero = {"output": "reference_image/character/hero", "take": 1}
    assert (offered["max"], offered["suggested"]["1"][0], offered["available"][0]) == (
        3, hero, {"output": "keyframe/shot_01", "take": 1},
    )

    job = client.post(SCENE_1 + "/slots/keyframe/changes", params=keyframe,
                      json={"take": 1, "change": "Remove the water", "references": [hero]})
    assert job.status_code == 202
    assert {key: job.json()[key] for key in ("kind", "step", "shot", "take", "change", "references")} == {
        "kind": "change_take", "step": "keyframe", "shot": "shot_02", "take": 1, "change": "Remove the water",
        "references": [hero],
    }
    worker.run_once()
    assert client.get(f"/jobs/{job.json()['id']}").json()["status"] == "succeeded"
    slot = client.get(SCENE_1 + "/slots/keyframe", params=keyframe).json()
    assert slot["selected"] == 2
    assert {key: slot["takes"][-1][key] for key in ("source", "inputs")} == {
        "source": "changed", "inputs": [{"output": "keyframe/shot_02", "take": 1}, hero],
    }

    voice = client.post(SCENE_1 + "/slots/voice/changes", params=keyframe, json={"take": 1, "change": "Louder"})
    assert (voice.status_code, voice.json()["detail"]) == (
        400, "Only images and videos can be changed by describing the change, not a voice take",
    )
    not_an_image = client.post(SCENE_1 + "/slots/keyframe/changes", params=keyframe, json={
        "take": 1, "change": "More", "references": [{"output": "voice/shot_02", "take": 1}],
    })
    assert not_an_image.status_code == 400
    video = client.post(SCENE_1 + "/slots/video/changes", params=keyframe, json={"take": 1, "change": "Slower"})
    assert (video.status_code, video.json()["step"]) == (202, "video")
    missing = client.post(SCENE_1 + "/slots/keyframe/changes", params=keyframe, json={"take": 9, "change": "More"})
    assert missing.status_code == 404
    # Only a script's change can be without words.
    blank = client.post(SCENE_1 + "/slots/keyframe/changes", params=keyframe, json={"take": 1, "change": " "})
    assert (blank.status_code, blank.json()["detail"]) == (400, "Describe the change to make")
    shots = client.post(SCENE_1 + "/slots/keyframe/changes", params=keyframe, json={
        "take": 1, "change": "More", "shots": ["shot_02"],
    })
    assert (shots.status_code, shots.json()["detail"]) == (
        400, "Only a script's change chooses shots, keeps a rule or depends on the take in use",
    )


def test_changing_a_reference_image(client, project_id, worker):
    client.post(f"/projects/{project_id}/characters", json={"name": "Hero", "description": "Tired"})
    asset = f"/projects/{project_id}/assets/character/hero"
    client.post(asset + "/takes", files={"file": ("hero.png", kit_png("drawn by hand"), "image/png")})
    assert client.get(asset + "/dependents").json() == []

    job = client.post(asset + "/changes", json={"take": 1, "change": "Give him a hat"})
    assert (job.status_code, job.json()["asset_id"], job.json()["take"]) == (202, "hero", 1)
    worker.run_once()
    slot = client.get(asset).json()["slot"]
    assert [take["source"] for take in slot["takes"]] == ["uploaded", "changed"]
    assert slot["takes"][-1]["inputs"] == [{"output": "reference_image/character/hero", "take": 1}]


def test_downloading_the_finished_scene(client, pipeline, project_id, produced):
    video = client.get(SCENE_1 + "/slots/assembly/file", params={"download": True})
    assert video.headers["content-disposition"] == 'attachment; filename="test-movie-scene-1.mp4"'
    assert video.content == pipeline.read_take(project_id, 1, "assembly")
    # Played rather than saved without download.
    assert "content-disposition" not in client.get(SCENE_1 + "/slots/assembly/file").headers

    # The captions share the video's name, so players find them beside it.
    captions = client.get(SCENE_1 + "/slots/subtitles/file", params={"download": True})
    assert captions.headers["content-disposition"] == 'attachment; filename="test-movie-scene-1.vtt"'
    srt = client.get(SCENE_1 + "/slots/subtitles/file", params={"download": True, "format": "srt"})
    assert srt.headers["content-disposition"] == 'attachment; filename="test-movie-scene-1.srt"'
    assert srt.headers["content-type"].startswith("application/x-subrip")
    assert srt.text.startswith("1\n00:00:")

    # Other outputs say what they are.
    voice = client.get(SCENE_1 + "/slots/voice/file", params={"shot": "shot_02", "download": True})
    assert voice.headers["content-disposition"] == 'attachment; filename="test-movie-scene-1-shot_02-voice.mp3"'
    not_captions = client.get(SCENE_1 + "/slots/assembly/file", params={"format": "srt"})
    assert (not_captions.status_code, not_captions.json()["detail"]) == (
        400, "Only captions can be converted to srt; the assembly take is a .mp4 file"
    )
    assert client.get(SCENE_1 + "/slots/subtitles/file", params={"format": "docx"}).status_code == 422


def test_setting_an_outputs_settings(client, project_id, produced):
    path = SCENE_1 + "/slots/lipsync/settings"

    def speaker(x, keyframe=1):
        return client.put(path, params={"shot": "shot_02"}, json={"speaker": {"x": x, "y": 0.4, "keyframe": keyframe}})

    settings = client.get(SCENE_1 + "/slots/lipsync", params={"shot": "shot_02"}).json()["settings"]
    assert settings == {"speaker": {"x": 0.5, "y": 0.4, "keyframe": 1}, "needed": True}
    assert speaker(1.5).status_code == 400
    # Settings are any JSON until the step's own model reads them, which takes no number that isn't one either.
    endless = json.dumps({"speaker": {"x": float("inf"), "y": 0.4, "keyframe": 1}})
    refused = client.put(path, params={"shot": "shot_02"}, content=endless, headers=JSON)
    assert refused.status_code == 400
    assert client.get(SCENE_1 + "/slots/lipsync", params={"shot": "shot_02"}).json()["settings"] == settings
    assert client.put(path, params={"shot": "shot_02"}, json={"mouth": "open"}).status_code == 400
    wrong = speaker(0.5, keyframe=3)
    assert wrong.status_code == 400
    assert wrong.json()["detail"] == "Keyframe take 1 is in use; mark the speaker on that one"
    video = client.put(SCENE_1 + "/slots/video/settings", params={"shot": "shot_02"}, json={})
    assert (video.status_code, video.json()["detail"]) == (400, "video takes no settings")
    # Moving it makes the lip-synced clip out of date; the scene made from it follows once it's made again.
    assert speaker(0.6).status_code == 204
    stale = {(row["step"], row["target"]["shot"]) for row in client.get(SCENE_1 + "/status").json()
             if row["state"] == "stale"}
    assert stale == {("lipsync", "shot_02")}


def test_where_lip_sync_finds_the_speaker_on_the_keyframe(client, project_id, produced, found_speakers):
    path = SCENE_1 + "/slots/lipsync/speaker"

    found = client.get(path, params={"shot": "shot_02"}).json()

    # Found in the middle of the keyframe (the fake finder's answer), whether or not it's marked.
    assert {key: found[key] for key in ("speaker", "picture", "take", "message")} == {
        "speaker": "Hero", "picture": "keyframe", "take": 1, "message": None,
    }
    assert found["box"] == pytest.approx([0.25, 0.25, 0.5, 0.5], abs=0.02)
    call = found_speakers.calls[-1]
    assert (call.video, call.mark, len(call.speaker), call.others) == (False, None, 1, [])
    found_speakers.finding = lambda call: speaker_faces.Found([None], 64, 36)
    assert client.get(path, params={"shot": "shot_02"}).json()["message"] == (
        "No face on the keyframe looks like Hero's reference image"
    )
    narration = client.get(path, params={"shot": "shot_01"}).json()
    assert (narration["box"], narration["message"]) == (None, "Only dialogue shots need lip sync")


def test_slot_target_errors(client, project_id, produced):
    no_shot = client.get(SCENE_1 + "/slots/voice")
    assert (no_shot.status_code, no_shot.json()["detail"]) == (400, "voice is per shot, so a shot is needed")
    assert client.get(SCENE_1 + "/slots/voice", params={"shot": "shot_99"}).status_code == 400
    script_file = client.get(SCENE_1 + "/slots/script/file")
    assert (script_file.status_code, script_file.json()["detail"]) == (400, "Take 1 has no media file")


# Bible assets


def test_reference_images(client, project_id, worker):
    client.post(f"/projects/{project_id}/characters", json={"name": "Hero", "description": "Tired"})
    asset = f"/projects/{project_id}/assets/character/hero"
    assert client.get(asset).json()["status"]["state"] == "pending"

    job = client.post(asset + "/jobs")
    assert job.status_code == 202
    worker.run_once()
    generated = client.get(asset).json()
    assert (generated["status"]["state"], len(generated["slot"]["takes"])) == ("done", 1)

    upload = client.post(asset + "/takes", files={"file": ("hero.png", kit_png("drawn by hand"), "image/png")})
    assert upload.json()["selected"] == 2
    assert client.get(asset + "/file").content == kit_png("drawn by hand")
    assert client.put(asset + "/selected", json={"take": 1}).status_code == 204
    assert client.get(asset + "/file").content != kit_png("drawn by hand")
    assert client.post(asset + "/accept").status_code == 204

    assert client.get(f"/projects/{project_id}/assets/character/nobody").status_code == 400
    assert client.get(f"/projects/{project_id}/assets/vehicle/hero").status_code == 422


def test_listing_every_reference_image(client, project_id, worker):
    project = f"/projects/{project_id}"
    client.post(project + "/props", json={"name": "Lamp", "description": "Brass"})
    client.post(project + "/characters", json={"name": "Hero", "description": "Tired"})
    client.post(project + "/assets/character/hero/images", json={"label": "Side view"})
    client.post(project + "/assets/character/hero/jobs")
    worker.run_once()

    listed = client.get(project + "/assets").json()
    assert [(row["target"]["asset_kind"], row["target"]["asset_id"], row["target"]["image"], row["state"])
            for row in listed] == [
        ("character", "hero", None, "done"),
        ("character", "hero", "side_view", "pending"),
        ("prop", "lamp", None, "pending"),
    ]
    assert (listed[0]["step"], listed[0]["takes"], listed[0]["selected"]) == ("reference_image", 1, 1)
    assert client.get("/projects/nope/assets").status_code == 404


# Jobs


def test_a_failed_job_says_what_failed_whole_and_in_parts(client, project_id, worker, kit):
    client.post(f"/projects/{project_id}/scenes", json={})
    kit.handlers[ModelType.TEXT] = lambda prompt: "not a script"
    job = client.post(SCENE_1 + "/jobs", json={"step": "script"}).json()
    worker.run_once()

    # The sentence names the output; the parts leave that to whoever names the job in their own words.
    told = {"error": "Script failed for scene 1: The model's script isn't JSON",
            "failure": {"step": "script", "scene": 1, "reason": "The model's script isn't JSON", "more": 0,
                        "rest_made": False}}
    failed = client.get(f"/jobs/{job['id']}").json()
    assert {key: failed[key] for key in ("status", *told)} == {"status": "failed", **told}
    [listed] = client.get(f"/projects/{project_id}/jobs", params={"status": "failed"}).json()
    assert {key: listed[key] for key in told} == told


def test_cancelling_jobs(client, project_id):
    client.post(f"/projects/{project_id}/scenes", json={})
    job = client.post(SCENE_1 + "/jobs", json={"action": "run_all"}).json()
    assert (job["error"], job["failure"]) == (None, None)

    cancelled = client.post(f"/jobs/{job['id']}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    again = client.post(f"/jobs/{job['id']}/cancel")
    assert (again.status_code, again.json()["detail"]) == (409, f"Job {job['id']} already finished (cancelled)")
    assert client.get(f"/projects/{project_id}/jobs", params={"status": "queued"}).json() == []
    active = client.post(SCENE_1 + "/jobs", json={"action": "run_all"}).json()
    listed = client.get(f"/projects/{project_id}/jobs", params={"status": ["queued", "running"]}).json()
    assert [(job["id"], job["current"]) for job in listed] == [(active["id"], [])]
    assert client.get("/jobs/999999").status_code == 404
    assert client.get("/projects/nope/jobs").status_code == 404


def test_a_job_id_is_a_number_a_job_can_have(client):
    for method, path in (("GET", "/jobs/{}"), ("POST", "/jobs/{}/cancel")):
        # The largest number the database can give a job is asked of it, and no job has it.
        largest = client.request(method, path.format(2**31 - 1))
        assert (largest.status_code, largest.json()) == (404, {"detail": "No job 2147483647"}), method
        # One past it would fail in the database, so it's refused as the path's "abc" is, and so is one below 1, where
        # the database starts counting.
        for problem, written in (
            ("less_than_equal", ("2147483648", "2147483648.0", "9" * 30)),
            ("greater_than_equal", ("0", "-1", "-2147483649")),
        ):
            for job_id in written:
                refused = client.request(method, path.format(job_id))
                assert refused.status_code == 422, (method, job_id)
                problems = [(each["type"], each["loc"]) for each in refused.json()["detail"]]
                assert problems == [(problem, ["path", "job_id"])], (method, job_id)


def test_edits_wait_only_for_what_a_running_job_is_making(client, queue, project_id):
    project = f"/projects/{project_id}"
    client.post(project + "/scenes", json={})
    client.post(project + "/characters", json={"name": "Hero", "description": "Tired"})
    client.post(project + "/characters", json={"name": "Guard", "description": "Bored"})
    job = client.post(SCENE_1 + "/jobs", json={"action": "run_all"}).json()
    running = queue.claim("elsewhere")
    voice = Action("voice", Target.for_shot(1, "shot_01"))
    hero = Action("reference_image", Target.for_asset("character", "hero"))
    for action in (voice, hero):
        assert queue.start_generation(running, action, None, exclusive=False) is None

    # What it isn't making can be edited, and files uploaded.
    assert client.put(SCENE_1 + "/direction", json={"direction": "Rain"}).status_code == 204
    assert client.post(project + "/documents", json={"name": "Brief", "text": "Keep it short"}).status_code == 201
    guard = client.post(project + "/assets/character/guard/takes",
                        files={"file": ("guard.png", kit_png("drawn"), "image/png")})
    assert guard.status_code == 201
    assert client.patch(project + "/characters/hero", json={"description": "Very tired"}).status_code == 200

    # Not what it's making, nor what holds that.
    busy = client.put(SCENE_1 + "/slots/voice/seed", params={"shot": "shot_01"}, json={"seed": 7})
    assert (busy.status_code, busy.json()["detail"]) == (
        409, f"Job {job['id']} is making the voice this changes; try again once it's done"
    )
    hero_takes = project + "/assets/character/hero/takes"
    assert client.post(hero_takes, files={"file": ("h.png", kit_png("x"))}).status_code == 409
    assert client.delete(project + "/characters/hero").status_code == 409
    assert client.delete(SCENE_1).status_code == 409
    assert client.delete(project).status_code == 409

    # Nothing, while it writes the script.
    for action in (voice, hero):
        queue.finish_generation(running, action, done=True)
    assert queue.start_generation(running, Action("script", Target.for_scene(1)), None, exclusive=True) is None
    busy = client.post(project + "/documents", json={"name": "Notes", "text": "Later"})
    assert (busy.status_code, busy.json()["detail"]) == (
        409, f"Job {job['id']} is making the script, and nothing else can be changed until it's done"
    )
    assert client.get(project + "/jobs").json()[0]["exclusive"] is True

    # Reading, queuing more and cancelling still work.
    assert client.get(SCENE_1 + "/status").status_code == 200
    assert client.post(SCENE_1 + "/jobs", json={"step": "script"}).status_code == 202
    assert client.post(f"/jobs/{job['id']}/cancel").json()["cancel_requested"] is True


# Orphaned media


def test_orphaned_media_is_listed_then_deleted(client, store, project_id, produced):
    recorded = set(store.media.keys())
    old, new = "test-movie/scenes/001/shots/shot_09/video/take_01.mp4", "test-movie/scenes/001/new.mp4"
    for key, hours_old in ((old, 2), (new, 0.5)):
        store.media.write(key, b"left behind")
        mtime = time.time() - hours_old * 3600
        os.utime(store.media.path(key), (mtime, mtime))

    assert client.get("/media/orphans").json() == [old]
    assert client.get("/media/orphans", params={"min_age_hours": 0.25}).json() == [new, old]
    assert client.get("/media/orphans", params={"min_age_hours": -1}).status_code == 422

    assert client.delete("/media/orphans").json() == [old]
    assert set(store.media.keys()) == recorded | {new}
    assert not store.media.path("test-movie/scenes/001/shots/shot_09").exists()


def test_an_age_of_orphaned_media_is_one_that_can_be_counted(client, store):
    old = "test-movie/scenes/001/shots/shot_09/video/take_01.mp4"
    store.media.write(old, b"left behind")
    mtime = time.time() - 2 * 3600
    os.utime(store.media.path(old), (mtime, mtime))
    assert client.get("/media/orphans").json() == [old]

    for method in ("GET", "DELETE"):
        # An age is counted in days, of which there can be 999999999: the hours of one more would fail to be counted
        # rather than find no file that old, so they're refused as an age below 0 is, and so is what's no number.
        for problem, written in (
            ("less_than", ("24000000000", "24000000000.0", "1e30")),
            ("finite_number", ("inf", "nan")),
            ("greater_than_equal", ("-1",)),
        ):
            for age in written:
                refused = client.request(method, "/media/orphans", params={"min_age_hours": age})
                assert refused.status_code == 422, (method, age)
                problems = [(each["type"], each["loc"]) for each in refused.json()["detail"]]
                assert problems == [(problem, ["query", "min_age_hours"])], (method, age)
        # The longest ages that can be counted, the last whole hour and the last number before the limit, are asked,
        # and no file is that old.
        for age in ("23999999999", "23999999999.999996"):
            longest = client.request(method, "/media/orphans", params={"min_age_hours": age})
            assert (longest.status_code, longest.json()) == (200, []), (method, age)
        assert store.media.keys() == [old], method

    # An age that a file has still finds it.
    assert client.delete("/media/orphans", params={"min_age_hours": 1.5}).json() == [old]
    assert store.media.keys() == []
