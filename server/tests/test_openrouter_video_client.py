import base64
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import av
import pytest
from conftest import Answer, use_api_keys

from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.errors import RateLimit
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.clients.openrouter_client import openrouter_api
from server.clients.openrouter_client.openrouter_api import OpenRouterApiError
from server.clients.openrouter_client.openrouter_video_client import OpenRouterVideoClient
from server.clients.payloads import SpokenLine, VideoInput, VideoSound
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType

[MODEL] = OpenRouterVideoClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n first frame"
JPEG = b"\xff\xd8\xff reference"
CLIP = mp4(64, 36, (200, 40, 40), panning(64, 36, 2), soundtrack=silent_mp3(2).data)
VIDEOS_URL = "https://openrouter.ai/api/v1/videos"
JOB_URL = f"{VIDEOS_URL}/gen-vid-1"
VIDEO_URL = f"{JOB_URL}/content?index=0"


def image(media_type: str, data: bytes) -> dict:
    url = f"data:{media_type};base64,{base64.b64encode(data).decode()}"
    return {"type": "image_url", "image_url": {"url": url}}


def job(status, **fields):
    return {"id": "gen-vid-1", "status": status, "polling_url": JOB_URL, **fields}


@pytest.fixture(autouse=True)
def api_key(monkeypatch, clock):
    """openrouter's API key is "test-key", and polling without waiting."""
    use_api_keys(monkeypatch, openrouter="test-key")


@pytest.fixture
def api(monkeypatch):
    """Replaces OpenRouter: creating a job answers its ID, each status request the next of statuses, and the video's
    address CLIP."""
    fake = SimpleNamespace(requests=[], statuses=[job("pending"), job("in_progress"), job("completed")])

    def fake_urlopen(request, timeout):
        fake.requests.append(request)
        if request.full_url == VIDEO_URL:
            return Answer(CLIP)
        if request.full_url == VIDEOS_URL:
            return Answer(json.dumps(job("pending")).encode())
        return Answer(json.dumps(fake.statuses.pop(0)).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return fake


def sent_body(api) -> dict:
    return json.loads(api.requests[0].data)


def streams(video: bytes) -> list[str]:
    with av.open(io.BytesIO(video), "r") as container:
        return [stream.type for stream in container.streams]


def refusing(monkeypatch, status, error, headers=None):
    message = Message()
    for name, value in (headers or {}).items():
        message[name] = value

    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"error": {"code": status, "message": "Something", **error}}).encode())
        raise urllib.error.HTTPError(request.full_url, status, "Refused", message, body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def refused() -> OpenRouterApiError:
    with pytest.raises(OpenRouterApiError) as caught:
        OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4))
    return caught.value


def test_registered_for_openrouter_video():
    assert BaseClient.get_client_class("openrouter", ModelType.VIDEO) is OpenRouterVideoClient
    assert str(MODEL) == "openrouter/alibaba/happywan"
    assert MODEL.clip_seconds == tuple(range(2, 46))
    assert MODEL.supports_first_frame and MODEL.supports_last_frame and MODEL.supports_sound
    assert (MODEL.max_voices, MODEL.supports_seed) == (0, False)


def test_sends_the_first_frame_then_waits_and_downloads_the_video(api):
    video = OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 6, first_frame=PNG, aspect_ratio="9:16"))

    create, *polls, fetch = api.requests
    assert (create.full_url, create.get_method()) == (VIDEOS_URL, "POST")
    # From a first frame the clip takes its shape, so no ratio is sent.
    assert sent_body(api) == {
        "model": "alibaba/happywan",
        "prompt": "A mug",
        "resolution": "720p",
        "duration": 6,
        "generate_audio": False,
        "frame_images": [{**image("image/png", PNG), "frame_type": "first_frame"}],
    }
    assert [poll.full_url for poll in polls] == [JOB_URL] * 3
    assert fetch.full_url == VIDEO_URL
    assert all(request.get_header("Authorization") == "Bearer test-key" for request in api.requests)
    assert streams(CLIP) == ["video", "audio"]
    assert streams(video) == ["video"]


def test_the_key_doesnt_follow_a_redirect_to_where_the_file_is_stored(api):
    openrouter_api.download("test-key", VIDEO_URL)

    [fetch] = api.requests
    # urllib copies a request's headers, not its unredirected ones, to the address it's sent on to.
    assert "Authorization" not in fetch.headers
    assert fetch.unredirected_hdrs["Authorization"] == "Bearer test-key"


def test_sends_reference_images_named_in_the_prompt_and_the_aspect_ratio(api):
    OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4, reference_images=(JPEG, PNG), aspect_ratio="21:9"))

    body = sent_body(api)
    assert body["prompt"] == "A mug\nReference image 1 is Image 1. Reference image 2 is Image 2."
    assert body["input_references"] == [image("image/jpeg", JPEG), image("image/png", PNG)]
    assert body["aspect_ratio"] == "21:9"
    assert "frame_images" not in body


def test_a_last_frame_follows_the_first(api):
    OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4, first_frame=PNG, last_frame=JPEG))

    assert [frame["frame_type"] for frame in sent_body(api)["frame_images"]] == ["first_frame", "last_frame"]


@pytest.mark.parametrize(("images", "said"), [
    ({"last_frame": PNG}, "only sent with a first frame"),
    ({"first_frame": PNG, "reference_images": (JPEG,)}, "a first frame or reference images, not both"),
])
def test_images_the_model_cant_take_together_are_refused_before_calling(api, images, said):
    with pytest.raises(ValueError, match=said):
        OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4, **images))
    assert not api.requests


def test_a_soundtrack_is_asked_for_described_and_kept(api):
    sound = VideoSound(lines=(SpokenLine("Mara", "Excuse me.", 1.5, voice="v-mara"),))
    video = OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4, sound=sound))

    body = sent_body(api)
    assert body["generate_audio"] is True
    # Voices aren't named: the model takes none.
    assert 'At 1.5s, Mara says: "Excuse me."' in body["prompt"]
    assert streams(video) == ["video", "audio"]


def test_uses_the_seconds_it_makes(api):
    client = OpenRouterVideoClient(MODEL)
    assert client.expected_usage(Size(seconds=5)) == {"seconds": 5}
    client.generate(VideoInput("A mug", 5))
    assert client.usage == {"seconds": 5}


@pytest.mark.parametrize(("status", "error", "kind"), [
    ("failed", "Generated video rejected by content moderation.", "refused"),
    ("failed", "DataInspectionFailed: Input data may contain inappropriate content.", "refused"),
    ("failed", "Something odd", "failed"),
    ("failed", None, "failed"),
    ("cancelled", None, "failed"),
    ("expired", None, "busy"),
])
def test_a_job_without_a_video_is_sorted_by_what_it_says(api, status, error, kind):
    api.statuses = [job(status, error=error)]
    client = OpenRouterVideoClient(MODEL)

    with pytest.raises(OpenRouterApiError, match=r"gen-vid-1 .* without a video") as caught:
        client.generate(VideoInput("A mug", 4))

    assert caught.value.kind == kind
    assert client.usage is None
    assert VIDEO_URL not in [request.full_url for request in api.requests]


def test_a_job_that_runs_too_long_is_given_up_on(api, clock):
    api.statuses = [job("in_progress")] * 200

    with pytest.raises(OpenRouterApiError, match="didn't finish in 1800 s") as caught:
        OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.kind == "busy"


@pytest.mark.parametrize(("status", "metadata", "kind"), [
    (400, {}, "invalid"),
    (400, {"provider_code": "DataInspectionFailed"}, "refused"),
    (403, {"reasons": ["violence"], "provider_name": "Alibaba"}, "refused"),
    (403, {"error_type": "content_policy_violation"}, "refused"),
    (403, {}, "setup"),
    (500, {}, "busy"),
])
def test_a_refusals_metadata_says_more_than_its_http_status(monkeypatch, status, metadata, kind):
    refusing(monkeypatch, status, {"metadata": metadata})
    assert refused().kind == kind


def test_credit_held_for_jobs_under_way_is_waited_for(monkeypatch):
    refusing(monkeypatch, 402, {"metadata": {"limit_source": "openrouter_in_flight_budget"}}, {"Retry-After": "40"})

    error = refused()

    assert (error.kind, error.out_of_credit) == ("busy", False)
    assert error.rate_limit == RateLimit(40, nothing_made=True)


@pytest.mark.parametrize("status", [402, 403])
def test_a_spending_limit_isnt_told_as_being_out_of_credit(monkeypatch, status):
    refusing(monkeypatch, status, {"metadata": {"limit_source": "openrouter_key_limit"}})

    error = refused()

    assert (error.kind, error.out_of_credit) == ("setup", False)
    assert "the spending limit set for its API key is used up" in error.message


def test_a_model_without_a_provider_says_to_check_the_accounts_settings(monkeypatch):
    refusing(monkeypatch, 404, {})
    error = refused()
    assert error.kind == "setup" and "privacy and provider settings" in error.message


def test_a_video_its_provider_hasnt_ready_yet_is_asked_for_again(monkeypatch, clock):
    asked = []

    def not_ready_then_ready(request, timeout):
        asked.append(request.full_url)
        if len(asked) == 1:
            raise urllib.error.HTTPError(request.full_url, 409, "Conflict", Message(), io.BytesIO(b"{}"))
        return Answer(CLIP)

    monkeypatch.setattr(urllib.request, "urlopen", not_ready_then_ready)
    assert openrouter_api.download("test-key", VIDEO_URL) == CLIP
    assert asked == [VIDEO_URL] * 2


def test_without_a_key_says_where_to_set_it(api, monkeypatch):
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        OpenRouterVideoClient(MODEL).generate(VideoInput("A mug", 4))
    assert caught.value.message == "OpenRouter's API key isn't set. Add it in Settings to use its models."
    assert not api.requests
