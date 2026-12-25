import base64
import io
import json
import urllib.error
import urllib.request
from email.message import Message

import av
import pytest
from conftest import use_api_keys

from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.google_client import gemini_api
from server.clients.google_client.google_video_client import GoogleVideoClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, mp4_shape, panning
from server.clients.payloads import TimedSound, VideoInput, VideoSound
from server.clients.video_files import without_audio
from server.clients.video_sound import SILENCE
from server.constants.ai_platforms import Model, ModelType

MODEL = Model("google", "gemini-omni-1.1-flash", ModelType.VIDEO)
PNG = b"\x89PNG\r\n\x1a\n first frame"
JPEG = b"\xff\xd8\xff reference"
WEBP = b"RIFF\x00\x00\x00\x00WEBP reference"
# A clip with a soundtrack, as Omni Flash makes them.
CLIP = mp4(64, 36, (200, 40, 40), panning(64, 36, 2), soundtrack=silent_mp3(2).data)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def interaction(*contents):
    return {"status": "completed", "model": MODEL.id, "steps": [{"type": "model_output", "content": list(contents)}]}


class Response(io.BytesIO):
    """An HTTP response with a JSON body, as urlopen returns it."""

    def __init__(self, answer):
        super().__init__(json.dumps(answer).encode())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    """google's API key is "test-key"."""
    use_api_keys(monkeypatch, google="test-key")


@pytest.fixture
def requests(monkeypatch):
    """Replaces the Gemini API with recording each request and answering with CLIP."""
    sent = []

    def fake_urlopen(request, timeout):
        sent.append((request, json.loads(request.data), timeout))
        return Response(interaction({"type": "video", "mime_type": "video/mp4", "data": b64(CLIP)}))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return sent


def streams(video: bytes) -> list[str]:
    with av.open(io.BytesIO(video), "r") as container:
        return [stream.type for stream in container.streams]


def test_registered_for_google_video():
    assert BaseClient.get_client_class("google", ModelType.VIDEO) is GoogleVideoClient


def test_sends_the_images_by_role_and_asks_for_silence(requests):
    GoogleVideoClient(MODEL).generate(
        VideoInput("A mug on a table", 6, first_frame=PNG, reference_images=(JPEG, WEBP), aspect_ratio="9:16"), seed=7
    )

    request, body, timeout = requests[0]
    assert request.full_url == gemini_api.INTERACTIONS_URL
    assert request.get_header("X-goog-api-key") == "test-key"
    assert timeout == gemini_api.TIMEOUT_SECONDS
    assert body == {
        "model": "gemini-omni-1.1-flash",
        "input": [
            {"type": "image", "data": b64(PNG), "mime_type": "image/png"},
            {"type": "image", "data": b64(JPEG), "mime_type": "image/jpeg"},
            {"type": "image", "data": b64(WEBP), "mime_type": "image/webp"},
            {
                "type": "text",
                "text": "[# Sources <FIRST_FRAME>@Image1] [# References <IMAGE_REF_0>@Image2 <IMAGE_REF_1>@Image3]\n"
                "A mug on a table\n"
                "Reference image 1 is <IMAGE_REF_0>. Reference image 2 is <IMAGE_REF_1>.\n"
                f"{SILENCE}",
            },
        ],
        "response_format": {"type": "video", "duration": "6s", "aspect_ratio": "9:16"},
        "store": False,
        "background": False,
        "stream": False,
        "generation_config": {"seed": 7},
    }


def test_a_last_frame_comes_after_the_first_and_is_told_in_words(requests):
    GoogleVideoClient(MODEL).generate(VideoInput("A mug", 6, first_frame=PNG, last_frame=JPEG))

    [*images, text] = requests[0][1]["input"]
    assert [image["data"] for image in images] == [b64(PNG), b64(JPEG)]
    assert text["text"].splitlines()[:3] == [
        "[# Sources <FIRST_FRAME>@Image1]",
        "A mug",
        "The clip starts on Image1 and ends on Image2: animate from the first to the second.",
    ]


def test_references_without_a_first_frame_start_at_the_first_image(requests):
    GoogleVideoClient(MODEL).generate(VideoInput("A mug", 4, reference_images=(JPEG,)))

    text = requests[0][1]["input"][-1]["text"]
    assert text.startswith("[# References <IMAGE_REF_0>@Image1]\n")


def test_a_prompt_alone_has_no_header_seed_or_aspect_ratio(requests):
    GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))

    body = requests[0][1]
    assert body["input"] == [{"type": "text", "text": f"A mug\n{SILENCE}"}]
    assert body["response_format"] == {"type": "video", "duration": "3s"}
    assert "generation_config" not in body


def test_returns_the_video_without_its_soundtrack(requests):
    video = GoogleVideoClient(MODEL).generate(VideoInput("A mug", 2))

    assert streams(CLIP) == ["video", "audio"]
    assert streams(video) == ["video"]
    # The clip's soundtrack ran a little past its 2 s of frames.
    assert mp4_shape(video) == (2.0, 64, 36)


def test_a_soundtrack_is_described_and_kept(requests):
    sound = VideoSound(effects=(TimedSound("Rain on a tin roof", 0, 4),), ambience="A quiet street")
    video = GoogleVideoClient(MODEL).generate(VideoInput("A mug", 4, sound=sound))

    text = requests[0][1]["input"][-1]["text"]
    assert text == (
        "A mug\nSoundtrack: At 0s: Rain on a tin roof (about 4s). Background ambience throughout: A quiet street. "
        "No other sound: no speech or music."
    )
    assert streams(video) == ["video", "audio"]


def test_a_clip_to_change_is_sent_inline_before_the_references_with_the_words_alone(requests):
    words = "Remove the cup\n\nKeep everything else in the video as it is."
    video = GoogleVideoClient(MODEL).generate(
        VideoInput(words, 2, video=CLIP, reference_images=(JPEG,), aspect_ratio="16:9"), seed=7
    )

    body = requests[0][1]
    assert body["input"] == [
        {"type": "video", "data": b64(CLIP), "mime_type": "video/mp4"},
        {"type": "image", "data": b64(JPEG), "mime_type": "image/jpeg"},
        {"type": "text", "text": words},
    ]
    # The change keeps the clip's length and shape, so neither is asked for.
    assert (body["response_format"], body["generation_config"]) == ({"type": "video"}, {"seed": 7})
    # Without a soundtrack asked for, the change's is dropped too.
    assert streams(video) == ["video"]


def test_a_changed_clip_keeps_its_soundtrack_where_sound_is_made_with_the_picture(requests):
    video = GoogleVideoClient(MODEL).generate(VideoInput("Remove the cup", 2, video=CLIP, sound=VideoSound()))

    assert requests[0][1]["input"][-1]["text"] == "Remove the cup"
    assert streams(video) == ["video", "audio"]


def test_without_audio_copies_the_frames_unchanged():
    def packets(video):
        with av.open(io.BytesIO(video), "r") as container:
            return [bytes(packet) for packet in container.demux(video=0) if packet.size]

    assert packets(without_audio(CLIP)) == packets(CLIP)


def test_an_unknown_image_type_is_refused(requests):
    with pytest.raises(ValueError, match="PNG, JPEG and WebP"):
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3, first_frame=b"GIF89a"))
    assert not requests


def test_no_video_says_what_came_back_instead(monkeypatch):
    answer = interaction({"type": "text", "text": "I can't make that."})
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Response(answer))

    with pytest.raises(gemini_api.GeminiApiError, match=r"returned no video \(status completed\): I can't make that"):
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))


def test_a_refused_request_gives_the_apis_message(monkeypatch):
    def refuse(request, timeout):
        body = Response({"error": {"message": "Requested video duration 11s 0ns exceeds the maximum"}})
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(gemini_api.GeminiApiError) as raised:
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 11))

    assert raised.value.kind == "invalid"
    assert "refused gemini-omni-1.1-flash (HTTP 400): Requested video duration" in str(raised.value)


def test_a_safety_block_is_a_refusal_with_googles_reason(monkeypatch):
    def block(request, timeout):
        message = "Request blocked due to safety violations (harmful content). Please modify your input and retry."
        body = Response({"error": {"message": message, "status": "INVALID_ARGUMENT"}})
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", block)

    with pytest.raises(gemini_api.GeminiApiError) as raised:
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))

    assert raised.value.kind == "refused"
    assert "(HTTP 400, INVALID_ARGUMENT): Request blocked due to safety violations" in str(raised.value)
    assert raised.value.message == (
        "Google's Gemini refused to make this: Request blocked due to safety violations (harmful content). "
        "Change what it's asked for and try again."
    )


def test_a_likeness_block_is_a_refusal_too(monkeypatch):
    # Gemini blocks a reference image it takes for a real person with a 400 and no status, worded without "safety".
    def block(request, timeout):
        message = ("Input blocked: Sorry, we can't create videos with real people's names or likenesses. Please "
                   "remove the reference and try again.")
        body = Response({"error": {"message": message}})
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", block)

    with pytest.raises(gemini_api.GeminiApiError) as raised:
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))

    assert raised.value.kind == "refused"
    assert raised.value.message == (
        "Google's Gemini refused to make this: Input blocked: Sorry, we can't create videos with real people's names "
        "or likenesses. Change what it's asked for and try again."
    )


def test_says_when_the_api_isnt_reachable(monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(gemini_api.GeminiApiError, match="isn't reachable: Name or service not known"):
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))


def test_without_a_key_says_where_to_set_it(monkeypatch, requests):
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        GoogleVideoClient(MODEL).generate(VideoInput("A mug", 3))
    assert caught.value.message == "Google's API key isn't set. Add it in Settings to use its models."
    assert not requests
