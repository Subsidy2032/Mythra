import hashlib
import io
import subprocess
from pathlib import Path

import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client import stable_audio_sound
from server.clients.local_client.local_sound_client import LocalSoundClient
from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType

MP3 = b"ID3 rumble"


@pytest.fixture
def model(store):
    """The local sound model as seeded in the test database."""
    return store.load_catalog().model("local", "stable-audio-3-medium")


@pytest.fixture
def runs(monkeypatch):
    """Replaces running Stable Audio 3 with recording its arguments, so no weights or GPU are needed."""
    calls = []

    def fake_generate(prompt, seconds, loop, seed):
        calls.append((prompt, seconds, loop, seed))
        return MP3

    monkeypatch.setattr(stable_audio_sound, "generate", fake_generate)
    return calls


def test_registered_for_local_sound():
    assert BaseClient.get_client_class("local", ModelType.SOUND) is LocalSoundClient


def test_catalog_says_what_it_can_do(model):
    assert (model.max_seconds, model.supports_seed, model.supports_audio_reference) == (120, True, False)


def test_makes_the_sound_as_long_as_asked_with_the_seed(model, runs):
    output = LocalSoundClient(model).generate(SoundInput("A door creaks", duration_seconds=2.5), seed=11)

    assert output == MP3
    assert runs == [("A door creaks", 2.5, False, 11)]


def test_asks_for_a_loop_for_ambience(model, runs):
    LocalSoundClient(model).generate(SoundInput("Rain on a roof", duration_seconds=20, loop=True))

    assert runs == [("Rain on a roof", 20, True, None)]


# Converting the checkpoint


SCRIPT = b"print('converting')"


@pytest.fixture
def conversion(monkeypatch, tmp_path):
    """Replaces the download, the script's URL and the conversion run, recording what they're given."""
    huggingface_hub = pytest.importorskip("huggingface_hub")
    constants = pytest.importorskip("huggingface_hub.constants")
    monkeypatch.setattr(constants, "HF_HOME", str(tmp_path / "hf"))
    checkpoint = tmp_path / "snapshot"
    checkpoint.mkdir()
    (checkpoint / "NOTICE").write_text("Stability AI")
    calls = {"downloads": [], "runs": []}

    def fake_download(repo, revision, allow_patterns):
        calls["downloads"].append((repo, revision))
        return str(checkpoint)

    def fake_run(command, check, cwd):
        calls["runs"].append(command)
        output = Path(command[command.index("--output_dir") + 1])
        output.mkdir()
        (output / "model_index.json").write_text("{}")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_download)
    monkeypatch.setattr(stable_audio_sound.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(SCRIPT))
    monkeypatch.setattr(stable_audio_sound, "CONVERSION_SCRIPT_SHA256", hashlib.sha256(SCRIPT).hexdigest())
    monkeypatch.setattr(subprocess, "run", fake_run)
    calls["checkpoint"] = checkpoint
    return calls


def test_converts_the_pinned_checkpoint_once_into_hf_home(conversion, tmp_path):
    target = stable_audio_sound.prepare()

    assert target == tmp_path / "hf" / "mythra" / f"stable-audio-3-medium-{stable_audio_sound.REVISION[:12]}"
    assert (target / "model_index.json").exists()
    # The license files go with the converted weights.
    assert (target / "NOTICE").read_text() == "Stability AI"
    assert conversion["downloads"] == [(stable_audio_sound.REPO, stable_audio_sound.REVISION)]
    [command] = conversion["runs"]
    checkpoint = conversion["checkpoint"]
    # Isolated (-I), so nothing beside the script can be imported in its place.
    assert command[1] == "-I" and command[2].endswith("convert_stable_audio_3_to_diffusers.py")
    assert command[command.index("--checkpoint_path") + 1] == str(checkpoint / "model.safetensors")
    assert command[command.index("--text_encoder_repo") + 1] == str(checkpoint / "t5gemma-b-b-ul2")
    # Nothing is left beside it.
    assert [path.name for path in target.parent.iterdir()] == [target.name]

    assert stable_audio_sound.prepare() == target
    assert len(conversion["runs"]) == 1


def test_refuses_a_conversion_script_that_isnt_the_pinned_one(conversion, monkeypatch):
    monkeypatch.setattr(stable_audio_sound, "CONVERSION_SCRIPT_SHA256", "0" * 64)

    with pytest.raises(RuntimeError, match="isn't the file it was checked as"):
        stable_audio_sound.prepare()
    assert conversion["runs"] == []
