import pytest
from conftest import KIT_MODELS, rate_limited

from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.clients.logged_client import Call, LoggedClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.clients.payloads import (
    ImageInput,
    LipSyncInput,
    MusicInput,
    SoundInput,
    SpeechInput,
    TextInput,
    VideoInput,
)
from server.clients.usage import Size, Usage, default_usage, size_of
from server.constants.ai_platforms import ModelType

MODELS = {model.id: model for model in KIT_MODELS}


@pytest.mark.parametrize(
    "payload, size",
    [
        (TextInput("abcd" * 10), Size(chars=40)),
        (ImageInput("A mug", reference_images=(b"a", b"b")), Size(chars=5, images=2)),
        (VideoInput("A mug", 5, first_frame=b"f", reference_images=(b"a",)), Size(chars=5, seconds=5, images=2)),
        (VideoInput("A mug", 5, first_frame=b"f", last_frame=b"l"), Size(chars=5, seconds=5, images=2)),
        (SpeechInput("Hello there", "voice"), Size(chars=11)),
        (MusicInput("Strings", 30), Size(chars=7, seconds=30)),
        (SoundInput("Rain", 12, loop=True), Size(chars=4, seconds=12)),
        ("A plain prompt", Size(chars=14)),
    ],
)
def test_the_size_of_each_payload(payload, size):
    assert size_of(payload) == size


def test_lip_sync_is_as_long_as_its_video():
    video = mp4(64, 36, (200, 40, 40), panning(64, 36, 4))

    assert size_of(LipSyncInput(video, silent_mp3(1).data)).seconds == pytest.approx(4, abs=0.1)
    assert size_of(LipSyncInput(b"not a video", b"")).seconds == 0


@pytest.mark.parametrize(
    "model_type, usage",
    [
        (ModelType.TEXT, {"input_tokens": 3}),
        (ModelType.IMAGE, {"images": 1}),
        (ModelType.VIDEO, {"seconds": 5}),
        (ModelType.SPEECH, {"characters": 10}),
        (ModelType.MUSIC, {"seconds": 5}),
        (ModelType.SOUND, {"seconds": 5}),
        (ModelType.LIPSYNC, {"seconds": 5}),
    ],
)
def test_by_default_a_call_uses_its_model_types_units(model_type, usage):
    assert default_usage(model_type, Size(chars=10, seconds=5)) == usage


def test_every_client_charges_by_units_it_names():
    for model in BaseClient.declared_models():
        assert BaseClient.get_client_class(model.platform, model.type).meters()


class Reporting(BaseClient[str, str], platform="usage-test", model_type=ModelType.TEXT):
    """Reports what its provider would: tokens, even when the call fails, unless reported is None."""

    reply: str | Exception = "ok"
    reported: Usage | None = {"input_tokens": 7, "output_tokens": 3}

    def generate(self, input_data: str, seed: int | None = None) -> str:
        self.usage = self.reported
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class Silent(BaseClient[ImageInput, bytes], platform="usage-test", model_type=ModelType.IMAGE):
    """Reports nothing, like most providers."""

    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        if input_data.prompt == "fail":
            raise RuntimeError("refused")
        return b"image"


def test_a_call_is_reported_with_what_its_provider_said_it_used():
    from server.constants.ai_platforms import Model

    model = Model("usage-test", "text", ModelType.TEXT)
    calls: list[Call] = []
    client = Reporting(model)
    LoggedClient(client, on_call=calls.append).generate("Hi")

    client.reply = RuntimeError("refused")
    with pytest.raises(RuntimeError):
        LoggedClient(client, on_call=calls.append).generate("Hi")

    assert calls == [
        Call(model, {"input_tokens": 7, "output_tokens": 3}, True),
        Call(model, {"input_tokens": 7, "output_tokens": 3}, False),
    ]


def test_without_a_report_a_call_used_what_it_asked_for_and_a_failure_nothing():
    from server.constants.ai_platforms import Model

    model = Model("usage-test", "image", ModelType.IMAGE)
    calls: list[Call] = []
    LoggedClient(Silent(model), on_call=calls.append).generate(ImageInput("A mug"))
    with pytest.raises(RuntimeError):
        LoggedClient(Silent(model), on_call=calls.append).generate(ImageInput("fail"))

    assert calls == [Call(model, {"images": 1}, True), Call(model, {}, False)]


@pytest.mark.parametrize(
    ("error", "reported", "refused"),
    [
        (rate_limited(5), None, True),
        # About a task already submitted, which may have been paid for.
        (rate_limited(5, nothing_made=False), None, False),
        (ProviderError("busy", "HTTP 503"), None, False),
        # Charged for something, whatever the error says.
        (rate_limited(5), {"input_tokens": 7}, False),
    ],
    ids=["submitting", "asking about a task", "overloaded", "reported as used"],
)
def test_a_call_keeps_the_rate_limit_that_refused_it_before_anything_was_made(error, reported, refused):
    from server.constants.ai_platforms import Model

    calls: list[Call] = []
    client = Reporting(Model("usage-test", "text", ModelType.TEXT))
    client.reply, client.reported = error, reported
    with pytest.raises(ProviderError):
        LoggedClient(client, on_call=calls.append).generate("Hi")

    [call] = calls
    assert not call.ok and call.usage == (reported or {})
    assert call.refusal is (error if refused else None)
