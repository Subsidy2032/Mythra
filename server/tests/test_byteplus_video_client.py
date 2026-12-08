import base64
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import av
import pytest

from server import config
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.byteplus_client import modelark_api
from server.clients.byteplus_client.byteplus_video_client import BytePlusVideoClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, mp4_shape, panning
from server.clients.payloads import SpokenLine, TimedSound, VideoInput, VideoSound
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType

[MODEL] = BytePlusVideoClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n first frame"
JPEG = b"\xff\xd8\xff reference"
# A clip with a soundtrack, as Seedance makes them when asked for one.
CLIP = mp4(64, 36, (200, 40, 40), panning(64, 36, 2), soundtrack=silent_mp3(2).data)
VIDEO_URL = "https://ark-content-generation.bytepluses.com/cgt-1.mp4"
TASKS_URL = f"{modelark_api.API_URL}/contents/generations/tasks"
TASK_URL = f"{TASKS_URL}/cgt-1"


def data_url(media_type: str, data: bytes) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode()}"


def task(status, **fields):
    return {"id": "cgt-1", "model": MODEL.id, "status": status, "created_at": 0, "updated_at": 0, **fields}


SUCCEEDED = task(
    "succeeded", content={"video_url": VIDEO_URL}, usage={"completion_tokens": 108900, "total_tokens": 108900},
    seed=42, resolution="720p", ratio="16:9", duration=5, framespersecond=24,
)


class Response(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def json_response(body) -> Response:
    return Response(json.dumps(body).encode())


@pytest.fixture(autouse=True)
def api_key(monkeypatch, tmp_path):
    """BYTEPLUS_API_KEY set to "test-key", an empty .env instead of the repo's, and polling without waiting."""
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("BYTEPLUS_API_KEY", "test-key")
    monkeypatch.setattr(modelark_api.time, "sleep", lambda seconds: None)


@pytest.fixture
def api(monkeypatch):
    """Replaces ModelArk: creating a task answers its ID, each status request the next of statuses, and the video's
    link CLIP."""
    fake = SimpleNamespace(requests=[], statuses=[task("queued"), task("running"), SUCCEEDED])

    def fake_urlopen(request, timeout):
        fake.requests.append(request)
        if request.full_url == VIDEO_URL:
            return Response(CLIP)
        if request.full_url == TASKS_URL:
            return json_response({"id": "cgt-1"})
        return json_response(fake.statuses.pop(0))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return fake


def sent_body(api) -> dict:
    return json.loads(api.requests[0].data)


def streams(video: bytes) -> list[str]:
    with av.open(io.BytesIO(video), "r") as container:
        return [stream.type for stream in container.streams]


def refusing(monkeypatch, status, body):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, status, "Refused", Message(), json_response(body))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def test_registered_for_byteplus_video():
    assert BaseClient.get_client_class("byteplus", ModelType.VIDEO) is BytePlusVideoClient
    assert MODEL.id == "dreamina-seedance-2-5-260628"
    assert MODEL.clip_seconds == tuple(range(4, 31))
    assert MODEL.supports_first_frame and MODEL.supports_sound
    assert (MODEL.max_voices, MODEL.supports_seed) == (0, False)


def test_sends_the_first_frame_then_waits_and_downloads_the_video(api):
    video = BytePlusVideoClient(MODEL).generate(VideoInput("A mug on a table", 6, first_frame=PNG, aspect_ratio="9:16"))

    create, *polls, fetch = api.requests
    assert (create.full_url, create.get_method()) == (TASKS_URL, "POST")
    assert create.get_header("Authorization") == "Bearer test-key"
    # From a first frame the clip takes its shape, so no ratio is sent.
    assert sent_body(api) == {
        "model": "dreamina-seedance-2-5-260628",
        "content": [
            {"type": "text", "text": "A mug on a table"},
            {"type": "image_url", "image_url": {"url": data_url("image/png", PNG)}, "role": "first_frame"},
        ],
        "resolution": "720p",
        "duration": 6,
        "generate_audio": False,
        "watermark": False,
    }
    assert [poll.full_url for poll in polls] == [TASK_URL] * 3
    assert all(poll.get_header("Authorization") == "Bearer test-key" for poll in polls)
    assert fetch.full_url == VIDEO_URL
    assert streams(video) == ["video"]


def test_sends_reference_images_named_in_the_prompt_and_the_aspect_ratio(api):
    BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, reference_images=(JPEG, PNG), aspect_ratio="21:9"))

    body = sent_body(api)
    assert body["content"] == [
        {"type": "text", "text": "A mug\nReference image 1 is @Image 1. Reference image 2 is @Image 2."},
        {"type": "image_url", "image_url": {"url": data_url("image/jpeg", JPEG)}, "role": "reference_image"},
        {"type": "image_url", "image_url": {"url": data_url("image/png", PNG)}, "role": "reference_image"},
    ]
    assert body["ratio"] == "21:9"


def test_a_last_frame_follows_the_first(api):
    assert MODEL.supports_last_frame
    BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, first_frame=PNG, last_frame=JPEG))

    assert [item.get("role") for item in sent_body(api)["content"]] == [None, "first_frame", "last_frame"]


def test_a_last_frame_without_a_first_is_refused_before_calling(api):
    with pytest.raises(ValueError, match="a last frame only with a first frame"):
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, last_frame=PNG))
    assert not api.requests


def test_a_first_frame_with_reference_images_is_refused_before_calling(api):
    assert not MODEL.supports_references_with_first_frame
    with pytest.raises(ValueError, match="a first frame or reference images, not both"):
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, first_frame=PNG, reference_images=(JPEG,)))
    assert not api.requests


def test_a_silent_clip_isnt_asked_for_sound_and_has_none(api):
    video = BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))

    assert sent_body(api)["generate_audio"] is False
    assert streams(CLIP) == ["video", "audio"]
    assert streams(video) == ["video"]
    assert mp4_shape(video) == (2.0, 64, 36)


def test_a_soundtrack_is_asked_for_described_and_kept(api):
    sound = VideoSound(
        lines=(SpokenLine("Mara", "Excuse me.", 1.5, voice="v-mara"),),
        effects=(TimedSound("A door slams", 2, 1),),
    )
    video = BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, sound=sound))

    body = sent_body(api)
    assert body["generate_audio"] is True
    # Voices aren't named: the model takes none.
    assert body["content"][0]["text"] == (
        'A mug\nSoundtrack: At 1.5s, Mara says: "Excuse me." At 2s: A door slams (about 1s). No other sound: no '
        "background ambience or music."
    )
    assert streams(video) == ["video", "audio"]


def test_reports_the_tokens_the_task_used(api):
    client = BytePlusVideoClient(MODEL)
    client.generate(VideoInput("A mug", 5))

    assert client.usage == {"tokens": 108900}


def test_expects_a_seconds_tokens_at_720p_before_the_call():
    assert BytePlusVideoClient(MODEL).expected_usage(Size(seconds=5)) == {"tokens": 108000}


def test_a_failed_task_says_why_and_is_sorted_by_its_code(api):
    error = {"code": "InputMediaMayContainRealPerson",
             "message": "The request failed because the input image may contain real person."}
    api.statuses = [task("failed", error=error)]

    with pytest.raises(modelark_api.ModelArkApiError, match="cgt-1 failed without a video: The request") as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4, first_frame=PNG))
    assert caught.value.kind == "refused"
    assert caught.value.message == (
        "BytePlus refused to make this: The request failed because the input image may contain real person. Change "
        "what it's asked for and try again."
    )
    assert VIDEO_URL not in [request.full_url for request in api.requests]


@pytest.mark.parametrize(("status", "error", "kind"), [
    ("failed", {"code": "InternalServiceError", "message": "Try again"}, "busy"),
    ("failed", {"code": "SomethingNew", "message": "Odd"}, "failed"),
    ("failed", None, "failed"),
    ("expired", None, "busy"),
    ("cancelled", None, "failed"),
])
def test_a_task_without_a_video_is_sorted_by_its_code_or_status(api, status, error, kind):
    api.statuses = [task(status, error=error)]

    with pytest.raises(modelark_api.ModelArkApiError) as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.kind == kind


def test_a_task_that_runs_too_long_is_given_up_on(api, monkeypatch):
    api.statuses = [task("running")] * 2
    clock = iter([0.0, modelark_api.TASK_TIMEOUT_SECONDS + 1])
    monkeypatch.setattr(modelark_api.time, "monotonic", lambda: next(clock))

    with pytest.raises(modelark_api.ModelArkApiError, match="didn't finish in 1800 s") as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.kind == "busy"


def test_a_refused_request_gives_the_apis_message_and_code(monkeypatch):
    refusing(monkeypatch, 400, {"error": {"code": "InvalidParameter", "message": "duration 31 is not valid",
                                          "param": "duration", "type": "BadRequest"}})

    with pytest.raises(modelark_api.ModelArkApiError,
                       match=r"\(HTTP 400\): duration 31 is not valid \(InvalidParameter\)") as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 31))
    assert caught.value.kind == "invalid"


@pytest.mark.parametrize(("status", "code", "kind"), [
    (401, "AuthenticationError", "setup"),
    (403, "AccountOverdueError", "setup"),
    (404, "ModelNotOpen", "setup"),
    (429, "SetLimitExceeded", "setup"),
    (429, "RateLimitExceeded.EndpointRPMExceeded", "busy"),
    (400, "InputTextSensitiveContentDetected", "refused"),
    (400, "MediaInvalid", "invalid"),
    (500, None, "busy"),
])
def test_modelarks_codes_say_more_than_its_http_status(monkeypatch, status, code, kind):
    refusing(monkeypatch, status, {"error": {"code": code, "message": "Something"}})

    with pytest.raises(modelark_api.ModelArkApiError) as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.kind == kind


def test_says_when_the_api_isnt_reachable(monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(modelark_api.ModelArkApiError, match="isn't reachable: Name or service not known") as caught:
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.kind == "busy"


def test_without_a_key_says_where_to_set_it(api, monkeypatch):
    monkeypatch.delenv("BYTEPLUS_API_KEY")

    with pytest.raises(MissingApiKeyError, match=r"Set BYTEPLUS_API_KEY in \.env to use byteplus models"):
        BytePlusVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert not api.requests
