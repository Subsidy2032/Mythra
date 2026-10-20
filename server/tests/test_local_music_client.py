import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client import ace_step_music
from server.clients.local_client.local_music_client import REPOS, LocalMusicClient
from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType

MP3 = b"ID3 composed"


@pytest.fixture
def model(store):
    """The local music model as seeded in the test database."""
    return store.load_catalog().model("local", "acestep-v1.5-xl-turbo")


@pytest.fixture
def runs(monkeypatch):
    """Replaces running ACE-Step with recording its arguments, so no weights or GPU are needed."""
    calls = []

    def fake_generate(repo, revision, prompt, seconds, reference, seed):
        calls.append((repo, revision, prompt, seconds, reference, seed))
        return MP3

    monkeypatch.setattr(ace_step_music, "generate", fake_generate)
    return calls


def test_registered_for_local_music():
    assert BaseClient.get_client_class("local", ModelType.MUSIC) is LocalMusicClient


def test_catalog_says_what_it_can_do(model):
    assert (model.max_seconds, model.supports_seed, model.supports_audio_reference) == (600, True, True)


def test_composes_the_prompt_as_long_as_asked_with_the_seed(model, runs):
    output = LocalMusicClient(model).generate(MusicInput("A slow music box waltz", duration_seconds=30), seed=7)

    assert output == MP3
    repo, revision = REPOS["acestep-v1.5-xl-turbo"]
    assert runs == [(repo, revision, "A slow music box waltz", 30, None, 7)]


def test_passes_a_reference_track_on(model, runs):
    LocalMusicClient(model).generate(MusicInput("Darker", duration_seconds=20, reference_audio=b"theme"))

    assert runs[0][4:] == (b"theme", None)
