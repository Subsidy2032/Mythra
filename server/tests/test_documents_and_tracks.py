import json
from datetime import timedelta

import mutagen
import pydantic
import pytest
from conftest import script_dict, shot, states, wav

from server.constants.ai_platforms import ModelType
from server.production import pipeline as pipeline_module
from server.production.audio import InvalidAudioError, read_audio
from server.production.models import MAX_DOCUMENT_CHARS, MAX_TOTAL_DOCUMENT_CHARS
from server.production.pipeline import StepFailedError
from server.production.suggestions import SuggestionRequest, text_prompt


def scene_with(pipeline, project_id, kit, script) -> int:
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    return number


def scored_with(track_id, needed=True):
    script = script_dict(shots=[shot("The hero waits", line="Here we go.", line_kind="narration")], music_needed=needed)
    script["music"]["track"] = track_id
    return script


# Documents


def test_documents_are_saved_with_the_project(pipeline, project_id):
    brief = pipeline.add_document(project_id, "Brand brief", "Friendly, never sarcastic.")
    assert brief.id == "brand_brief"
    pipeline.add_document(project_id, "Legal", "Say 'terms apply'.")

    pipeline.update_document(project_id, "brand_brief", text="Friendly and warm.")
    pipeline.delete_document(project_id, "legal")

    documents = pipeline.load_project(project_id).documents
    assert [(d.id, d.name, d.text) for d in documents] == [("brand_brief", "Brand brief", "Friendly and warm.")]
    with pytest.raises(ValueError, match="already exists"):
        pipeline.add_document(project_id, "Brand brief", "Again")
    with pytest.raises(LookupError, match="No document 'legal'"):
        pipeline.delete_document(project_id, "legal")


def test_documents_are_kept_to_a_size_prompts_can_hold(pipeline, project_id):
    with pytest.raises(ValueError):
        pipeline.add_document(project_id, "Huge", "x" * (MAX_DOCUMENT_CHARS + 1))
    for number in range(MAX_TOTAL_DOCUMENT_CHARS // MAX_DOCUMENT_CHARS):
        pipeline.add_document(project_id, f"Part {number}", "x" * MAX_DOCUMENT_CHARS)
    with pytest.raises(ValueError, match="together they can have"):
        pipeline.add_document(project_id, "One more", "x")

    pipeline.update_document(project_id, "part_0", text="short")
    pipeline.add_document(project_id, "One more", "x" * 100)
    with pytest.raises(ValueError, match="together they can have"):
        pipeline.update_document(project_id, "part_0", text="x" * MAX_DOCUMENT_CHARS)
    assert pipeline.load_project(project_id).document("part_0").text == "short"


def test_script_follows_the_documents_and_goes_stale_when_they_change(pipeline, project_id, kit):
    pipeline.add_document(project_id, "Brief", "Always end on the product.")
    scene = scene_with(pipeline, project_id, kit, script_dict())

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert 'Project document "Brief" (follow it):\nAlways end on the product.\n' in prompt
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}

    pipeline.update_document(project_id, "brief", text="Always end on the logo.")
    assert states(pipeline, project_id, scene, "script") == {("script", None): "stale"}


def test_suggestions_read_the_documents_but_images_dont(pipeline, kit, store, kit_catalog):
    store.set_default_model("kit", "kit-text")
    store.set_default_model("kit", "kit-image")
    draft = {"characters": [{"name": "Mara", "description": "A keeper"}],
             "documents": [{"name": "Brief", "text": "Use the word 'sparkle'."}]}

    prompt = text_prompt(SuggestionRequest.model_validate({"field": "premise", "draft": draft}))
    pipeline.suggest(SuggestionRequest.model_validate(
        {"field": "image", "draft": draft, "entry": {"kind": "character", "index": 0}}
    ))

    assert "Use the word 'sparkle'." in prompt
    [image] = kit.calls_of(ModelType.IMAGE)
    assert "sparkle" not in image.prompt


def test_draft_documents_are_limited_too():
    too_long = [{"name": str(n), "text": "x" * MAX_DOCUMENT_CHARS} for n in range(4)]
    with pytest.raises(pydantic.ValidationError, match="together they can have"):
        SuggestionRequest.model_validate({"field": "title", "draft": {"documents": too_long}})


def test_api_documents(client, project_id):
    created = client.post(f"/projects/{project_id}/documents", json={"name": "Brief", "text": "Be bold."})
    assert (created.status_code, created.json()) == (201, {"id": "brief", "name": "Brief", "text": "Be bold."})
    assert client.patch(f"/projects/{project_id}/documents/brief", json={"text": "Be bolder."}).json()["text"] == (
        "Be bolder.")
    assert client.get(f"/projects/{project_id}").json()["documents"][0]["text"] == "Be bolder."
    too_long = client.post(f"/projects/{project_id}/documents",
                           json={"name": "X", "text": "x" * (MAX_DOCUMENT_CHARS + 1)})
    assert too_long.status_code == 422
    assert client.delete(f"/projects/{project_id}/documents/brief").status_code == 204
    assert client.get(f"/projects/{project_id}").json()["documents"] == []


# Tracks


def test_audio_files_are_read_for_their_format_and_length():
    assert read_audio(wav(2.5)) == (".wav", 2.5)
    with pytest.raises(InvalidAudioError, match="isn't MP3, WAV"):
        read_audio(b"not audio")


def test_a_file_that_breaks_its_reader_isnt_audio(monkeypatch):
    # As a damaged Ogg file can.
    def broken(*args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(mutagen, "File", broken)
    with pytest.raises(InvalidAudioError) as refused:
        read_audio(wav())
    assert str(refused.value) == "The file can't be read as audio"


def test_tracks_are_saved_with_their_file(pipeline, project_id, store):
    track = pipeline.add_track(project_id, "Fizz Jingle", wav(2.0), description="Upbeat whistling")

    assert (track.id, track.duration_seconds, track.description) == ("fizz_jingle", 2.0, "Upbeat whistling")
    assert track.media_key.startswith(f"{project_id}/tracks/fizz_jingle/") and track.media_key.endswith(".wav")
    assert pipeline.track_path(project_id, "fizz_jingle").read_bytes() == wav(2.0)
    assert pipeline.load_project(project_id).tracks == [track]
    pipeline.update_track(project_id, "fizz_jingle", name="Jingle")
    assert pipeline.load_project(project_id).track("fizz_jingle").name == "Jingle"


def test_tracks_must_be_audio_and_not_too_large(pipeline, project_id, monkeypatch):
    with pytest.raises(InvalidAudioError):
        pipeline.add_track(project_id, "Noise", b"not audio")
    monkeypatch.setattr(pipeline_module, "MAX_TRACK_BYTES", 10)
    with pytest.raises(ValueError, match="at most"):
        pipeline.add_track(project_id, "Long", wav())
    assert pipeline.load_project(project_id).tracks == []


def test_deleting_a_track_deletes_its_file(pipeline, project_id):
    track = pipeline.add_track(project_id, "Jingle", wav())
    path = pipeline.track_path(project_id, "jingle")

    pipeline.delete_track(project_id, track.id)

    assert not path.exists()
    assert pipeline.load_project(project_id).tracks == []


def test_track_files_are_not_orphans(pipeline, project_id, store):
    track = pipeline.add_track(project_id, "Jingle", wav())
    assert track.media_key not in store.orphaned_media(min_age=timedelta(0))


def test_a_track_can_have_a_long_name(pipeline, project_id, store):
    track = pipeline.add_track(project_id, "a" * 100, wav())
    assert (len(track.id), track.name) == (64, "a" * 100)
    assert pipeline.load_project(project_id).tracks == [track]
    assert pipeline.track_path(project_id, track.id).read_bytes() == wav()
    assert store.orphaned_media(min_age=timedelta(0)) == []


def test_script_can_score_a_scene_with_a_track(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Jingle", wav(2.0), description="Upbeat whistling")
    scene = scene_with(pipeline, project_id, kit, scored_with("jingle"))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "- jingle: Jingle, 2s, Upbeat whistling" in prompt
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "music")

    assert kit.calls_of(ModelType.MUSIC) == []
    take = pipeline.slot(project_id, scene, "music").selected_take()
    assert (take.source, take.duration_seconds, take.media_key.endswith(".wav")) == ("track", 2.0, True)
    assert pipeline.take_path(project_id, scene, "music").read_bytes() == wav(2.0)


def test_music_goes_stale_when_its_track_is_deleted(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Jingle", wav())
    scene = scene_with(pipeline, project_id, kit, scored_with("jingle"))
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "music")

    pipeline.delete_track(project_id, "jingle")

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "music"]
    assert status.state == "stale"
    assert "isn't in the film" in status.message
    # The scene keeps its copy.
    assert pipeline.take_path(project_id, scene, "music").read_bytes() == wav()


def test_replacing_a_tracks_audio_keeps_its_id_and_makes_its_copies_stale(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Jingle", wav(2.0))
    scene = scene_with(pipeline, project_id, kit, scored_with("jingle"))
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "music")
    old = pipeline.track_path(project_id, "jingle")

    track = pipeline.replace_track_file(project_id, "jingle", wav(3.0))

    assert (track.id, track.duration_seconds) == ("jingle", 3.0)
    assert pipeline.track_path(project_id, "jingle").read_bytes() == wav(3.0)
    assert not old.exists()
    assert states(pipeline, project_id, scene, "music") == {("music", None): "stale"}
    with pytest.raises(InvalidAudioError):
        pipeline.replace_track_file(project_id, "jingle", b"not audio")
    assert pipeline.track_path(project_id, "jingle").read_bytes() == wav(3.0)


def test_a_track_of_another_kind_makes_the_scenes_using_it_stale(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Jingle", wav())
    scene = scene_with(pipeline, project_id, kit, scored_with("jingle"))
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "music")

    pipeline.update_track(project_id, "jingle", kind="ambience")

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "music"]
    assert status.state == "stale"
    assert "as music, but it's ambience" in status.message
    [script] = [s for s in pipeline.status(project_id, scene) if s.step == "script"]
    assert (script.state, script.message) == ("stale", "The script uses track 'jingle' as music, but it's ambience now")


def test_scripts_that_use_a_deleted_track_go_stale(pipeline, project_id, kit):
    pipeline.add_track(project_id, "Jingle", wav())
    scene = scene_with(pipeline, project_id, kit, scored_with("jingle"))

    pipeline.delete_track(project_id, "jingle")

    [script] = [s for s in pipeline.status(project_id, scene) if s.step == "script"]
    assert (script.state, script.message) == ("stale", "The script uses track 'jingle', which was deleted")


@pytest.mark.parametrize(("script", "error"), [
    (scored_with("ghost"), "unknown track 'ghost'"),
    (scored_with("jingle", needed=False), "isn't needed"),
])
def test_script_track_must_exist_and_be_needed(pipeline, project_id, kit, script, error):
    pipeline.add_track(project_id, "Jingle", wav())
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    with pytest.raises(StepFailedError, match=error):
        pipeline.run(project_id, scene, "script")


def test_api_tracks(client, project_id):
    created = client.post(f"/projects/{project_id}/tracks", data={"name": "Jingle", "description": "Upbeat"},
                          files={"file": ("jingle.wav", wav(1.0))})
    assert created.status_code == 201
    assert {key: created.json()[key] for key in ("id", "name", "description", "duration_seconds")} == {
        "id": "jingle", "name": "Jingle", "description": "Upbeat", "duration_seconds": 1.0,
    }
    served = client.get(f"/projects/{project_id}/tracks/jingle/file")
    assert (served.content, served.headers["content-type"]) == (wav(1.0), "audio/wav")
    assert client.patch(f"/projects/{project_id}/tracks/jingle", json={"name": "Theme"}).json()["name"] == "Theme"
    assert client.patch(f"/projects/{project_id}/tracks/jingle", json={"kind": "effect"}).json()["kind"] == "effect"
    assert client.patch(f"/projects/{project_id}/tracks/jingle", json={"kind": "noise"}).status_code == 422
    replaced = client.put(f"/projects/{project_id}/tracks/jingle/file", files={"file": ("new.wav", wav(2.0))})
    assert (replaced.status_code, replaced.json()["duration_seconds"]) == (200, 2.0)
    assert client.get(f"/projects/{project_id}/tracks/jingle/file").content == wav(2.0)

    bad = client.post(f"/projects/{project_id}/tracks", data={"name": "Bad"}, files={"file": ("x.mp3", b"nope")})
    assert (bad.status_code, bad.json()["detail"]) == (400, "The file isn't MP3, WAV, M4A, Ogg or FLAC audio")

    assert client.delete(f"/projects/{project_id}/tracks/jingle").status_code == 204
    assert client.get(f"/projects/{project_id}/tracks/jingle/file").status_code == 404
