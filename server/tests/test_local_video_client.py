import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client import ltx_video
from server.clients.local_client.local_video_client import SIZES, LocalVideoClient
from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType

MP4 = b"mp4 generated"
KEYFRAME = b"\x89PNG keyframe"


@pytest.fixture
def model(store):
    """The local video model as synced into the test database."""
    return store.load_catalog().model("local", "ltx-2.5-distilled")


@pytest.fixture
def runs(monkeypatch):
    """Replaces running the model with recording its arguments, so no weights or GPU are needed."""
    calls = []

    def fake_generate(repo, revision, prompt, first_frame, width, height, seconds, seed):
        calls.append((repo, revision, prompt, first_frame, width, height, seconds, seed))
        return MP4

    monkeypatch.setattr(ltx_video, "generate", fake_generate)
    return calls


def test_registered_for_local_video():
    assert BaseClient.get_client_class("local", ModelType.VIDEO) is LocalVideoClient


def test_catalog_ratios_all_have_a_size(model):
    assert model.supports_first_frame and model.clip_seconds
    assert set(model.aspect_ratios) <= SIZES.keys()


def test_sizes_are_multiples_of_32():
    assert all(side % 32 == 0 for size in SIZES.values() for side in size)


def test_animates_the_keyframe_at_the_ratios_size(model, runs):
    output = LocalVideoClient(model).generate(VideoInput("Noa stops to drink", 4, KEYFRAME, (), "9:16"), seed=7)

    assert output == MP4
    assert runs == [("Lightricks/LTX-2.5-Diffusers", "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3", "Noa stops to drink",
                     KEYFRAME, 544, 960, 4, 7)]


def test_without_a_keyframe_it_cant_start(model, runs):
    with pytest.raises(ValueError, match="starts every clip from the shot's keyframe"):
        LocalVideoClient(model).generate(VideoInput("Noa stops to drink", 4))
    assert not runs


@pytest.mark.parametrize(("seconds", "frames"), [(3, 73), (4, 97), (3.5, 89), (5, 121)])
def test_frame_counts_are_on_the_models_grid_and_long_enough(seconds, frames):
    assert ltx_video.frame_count(seconds) == frames
    assert (frames - 1) % 8 == 0 and frames >= seconds * ltx_video.FRAME_RATE
