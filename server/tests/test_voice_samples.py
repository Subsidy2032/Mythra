from datetime import timedelta

import pytest
from conftest import QUIET_SPEECH, states, wav

from server.clients.mock_client.mock_speech_client import MockSpeechClient
from server.constants.ai_platforms import ModelType
from server.production import pipeline as pipeline_module
from server.production.audio import InvalidAudioError


def hero_scene(pipeline, project_id) -> int:
    """A scene of the kit's default script, whose second shot the hero speaks, with its voices done."""
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")
    return scene


# Cloning


def test_cloned_voice_becomes_the_characters_voice(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")

    cloned = pipeline.clone_voice(project_id, "hero", wav(3.0), consent_by="alice")

    assert (cloned.platform, cloned.voice.id) == ("kit", "kit-clone-1")
    assert kit.clones == [("Test Movie: Hero", wav(3.0))]
    hero = pipeline.load_project(project_id).character("hero")
    assert hero.voices == {"kit": "kit-clone-1"}
    assert hero.voice_sample == cloned.sample
    assert (hero.voice_sample.duration_seconds, hero.voice_sample.consent_by) == (3.0, "alice")
    assert hero.voice_sample.media_key.startswith(f"{project_id}/voice_samples/characters/hero/")
    assert pipeline.voice_sample_path(project_id, "hero").read_bytes() == wav(3.0)


def test_deleting_a_character_deletes_their_recording(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.clone_voice(project_id, "hero", wav(3.0), consent_by="alice")
    recording = pipeline.voice_sample_path(project_id, "hero")

    pipeline.delete_entry(project_id, "character", "hero")

    assert not recording.exists()


def test_narrator_voice_can_be_cloned(pipeline, project_id, kit):
    pipeline.clone_voice(project_id, None, wav(), consent_by="alice")

    project = pipeline.load_project(project_id)
    assert project.narrator_voices == {"kit": "kit-clone-1"}
    assert project.narrator_voice_sample.media_key.startswith(f"{project_id}/voice_samples/narrator/")
    assert kit.clones[0][0] == "Test Movie: Narrator"
    assert pipeline.voice_sample_path(project_id, None).read_bytes() == wav()


def test_cloning_needs_consent(pipeline, project_id, kit):
    with pytest.raises(ValueError, match="permission to clone"):
        pipeline.clone_voice(project_id, None, wav(), consent_by=None)
    assert kit.clones == []


def test_recordings_must_be_audio_and_not_too_large(pipeline, project_id, kit, monkeypatch):
    with pytest.raises(InvalidAudioError):
        pipeline.clone_voice(project_id, None, b"not audio", consent_by="alice")
    monkeypatch.setattr(pipeline_module, "MAX_VOICE_SAMPLE_BYTES", 10)
    with pytest.raises(ValueError, match="at most"):
        pipeline.clone_voice(project_id, None, wav(), consent_by="alice")
    assert kit.clones == []


def test_models_that_cant_clone_are_refused(pipeline, project_id, kit):
    pipeline.set_model(project_id, "voice", QUIET_SPEECH.platform, QUIET_SPEECH.id)

    with pytest.raises(ValueError, match="kit-quiet/kit-quiet-speech can't clone voices"):
        pipeline.clone_voice(project_id, None, wav(), consent_by="alice")
    assert pipeline.load_project(project_id).narrator_voice_sample is None


def test_unknown_character_is_refused_before_cloning(pipeline, project_id, kit):
    with pytest.raises(LookupError, match="No character 'ghost'"):
        pipeline.clone_voice(project_id, "ghost", wav(), consent_by="alice")
    assert kit.clones == []


def test_a_new_recording_replaces_the_old_one_and_its_file(pipeline, project_id, kit):
    first = pipeline.clone_voice(project_id, None, wav(1.0), consent_by="alice")
    old_path = pipeline.store.media.path(first.sample.media_key)

    second = pipeline.clone_voice(project_id, None, wav(2.0), consent_by="alice")

    assert not old_path.exists()
    project = pipeline.load_project(project_id)
    assert (project.narrator_voices, project.narrator_voice_sample) == ({"kit": "kit-clone-2"}, second.sample)


def test_cloning_makes_the_speakers_voice_takes_stale(pipeline, project_id, kit):
    scene = hero_scene(pipeline, project_id)

    pipeline.clone_voice(project_id, "hero", wav(), consent_by="alice")

    assert states(pipeline, project_id, scene, "voice") == {("voice", "shot_01"): "done", ("voice", "shot_02"): "stale"}
    pipeline.run(project_id, scene, "voice")
    assert kit.calls_of(ModelType.SPEECH)[-1].voice == "kit-clone-1"


def test_recordings_are_not_orphans(pipeline, project_id, store, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    keys = [pipeline.clone_voice(project_id, speaker, wav(), consent_by="alice").sample.media_key
            for speaker in ("hero", None)]

    assert not set(keys) & set(store.orphaned_media(min_age=timedelta(0)))


def test_no_recording_no_file(pipeline, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    with pytest.raises(LookupError, match="Hero's voice wasn't cloned"):
        pipeline.voice_sample_path(project_id, "hero")
    with pytest.raises(LookupError, match="narrator's voice wasn't cloned"):
        pipeline.voice_sample_path(project_id, None)


def test_mock_clones_the_same_recording_into_the_same_voice(store):
    model = store.load_catalog().model("mock", "mock-speech")
    mock = MockSpeechClient(model)

    assert model.supports_voice_cloning
    assert mock.clone_voice("A", wav()).id == mock.clone_voice("B", wav()).id != mock.clone_voice("A", wav(1.0)).id


# API


def test_api_clones_voices_with_the_users_consent(client, pipeline, project_id, kit):
    client.post(f"/projects/{project_id}/characters", json={"name": "Hero", "description": ""})

    cloned = client.put(f"/projects/{project_id}/characters/hero/voice-sample", data={"consent": "true"},
                        files={"file": ("hero.wav", wav(2.0))})

    assert cloned.status_code == 200
    assert cloned.json() == {"platform": "kit", "voice_id": "kit-clone-1", "duration_seconds": 2.0}
    assert pipeline.load_project(project_id).character("hero").voice_sample.consent_by == "tester"
    served = client.get(f"/projects/{project_id}/characters/hero/voice-sample/file")
    assert (served.content, served.headers["content-type"]) == (wav(2.0), "audio/wav")

    narrator = client.put(f"/projects/{project_id}/narrator/voice-sample", data={"consent": "true"},
                          files={"file": ("narrator.wav", wav(1.0))})
    assert narrator.json()["voice_id"] == "kit-clone-2"
    assert client.get(f"/projects/{project_id}/narrator/voice-sample/file").content == wav(1.0)


def test_api_voice_sample_errors(client, project_id, kit):
    url = f"/projects/{project_id}/narrator/voice-sample"
    refused = client.put(url, data={"consent": "false"}, files={"file": ("n.wav", wav())})
    assert (refused.status_code, refused.json()["detail"]) == (
        400, "Confirm that you have the speaker's permission to clone their voice",
    )
    assert client.put(url, files={"file": ("n.wav", wav())}).status_code == 422
    bad = client.put(url, data={"consent": "true"}, files={"file": ("n.mp3", b"nope")})
    assert (bad.status_code, bad.json()["detail"]) == (400, "The file isn't MP3, WAV, M4A, Ogg or FLAC audio")
    missing = client.put(f"/projects/{project_id}/characters/ghost/voice-sample", data={"consent": "true"},
                         files={"file": ("g.wav", wav())})
    assert missing.status_code == 404
    assert client.get(f"/projects/{project_id}/narrator/voice-sample/file").status_code == 404
    assert kit.clones == []


def test_api_says_which_models_clone_voices(client, kit_catalog):
    speech = {model["id"]: model["supports_voice_cloning"] for model in client.get("/models?type=speech").json()}
    assert (speech["kit-speech"], speech["kit-quiet-speech"], speech["mock-speech"]) == (True, False, True)
