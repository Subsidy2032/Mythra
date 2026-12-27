import base64
import io
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.message import Message
from types import SimpleNamespace

import av
import pytest
from conftest import use_api_keys

from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.kling_client import kling_api
from server.clients.kling_client.kling_client import packages_plan
from server.clients.kling_client.kling_video_client import KlingVideoClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, mp4_shape, panning
from server.clients.payloads import SpokenLine, TimedSound, VideoInput, VideoSound, Voice
from server.clients.usage import Subscription
from server.clients.video_sound import SILENCE
from server.constants.ai_platforms import ModelType

[MODEL] = KlingVideoClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n first frame"
JPEG = b"\xff\xd8\xff reference"
WEBP = b"RIFF\x00\x00\x00\x00WEBP reference"
# A clip with a soundtrack, as Kling 4.0 makes them.
CLIP = mp4(64, 36, (200, 40, 40), panning(64, 36, 2), soundtrack=silent_mp3(2).data)
VIDEO_URL = "https://v1-kling.klingai.com/output/task-1.mp4"
CREATE_URL = f"{kling_api.API_URL}/omni-video/kling-4.0"
POLL_URL = f"{kling_api.API_URL}/tasks?task_ids=task-1"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def task(status, **fields):
    return {"id": "task-1", "status": status, "create_time": 0, "update_time": 0, **fields}


def answer(data, code=0, message="SUCCEED"):
    return {"code": code, "message": message, "request_id": "request-1", "data": data}


SUCCEEDED = task("succeeded", outputs=[{"type": "video", "id": "video-1", "url": VIDEO_URL, "duration": "2"}])


class Response(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def json_response(body) -> Response:
    return Response(json.dumps(body).encode())


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    """kling's API key is "test-key", and polling without waiting."""
    use_api_keys(monkeypatch, kling="test-key")
    monkeypatch.setattr(kling_api.time, "sleep", lambda seconds: None)


@pytest.fixture
def api(monkeypatch):
    """Replaces Kling: creating a task answers submitted, each status request the next of statuses, and the video's
    URL CLIP."""
    fake = SimpleNamespace(requests=[], statuses=[task("processing"), SUCCEEDED])

    def fake_urlopen(request, timeout):
        fake.requests.append(request)
        if request.full_url == VIDEO_URL:
            return Response(CLIP)
        if request.full_url == CREATE_URL:
            return json_response(answer(task("submitted")))
        return json_response(answer([fake.statuses.pop(0)]))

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


def test_registered_for_kling_video():
    assert BaseClient.get_client_class("kling", ModelType.VIDEO) is KlingVideoClient
    assert MODEL.id == "kling-4.0"


def test_sends_the_images_by_role_then_waits_and_downloads_the_video(api):
    video = KlingVideoClient(MODEL).generate(
        VideoInput("A mug on a table", 6, first_frame=PNG, reference_images=(JPEG, PNG), aspect_ratio="9:16")
    )

    create, *polls, fetch = api.requests
    assert create.full_url == CREATE_URL
    assert create.get_header("Authorization") == "Bearer test-key"
    assert sent_body(api) == {
        "contents": [
            {
                "type": "prompt",
                "text": "A mug on a table\n@start is the first frame.\n"
                f"Reference image 1 is @image_1. Reference image 2 is @image_2.\n{SILENCE}",
            },
            {"type": "first_frame", "url": b64(PNG), "id": "start"},
            {"type": "refer_image", "url": b64(JPEG), "id": "image_1"},
            {"type": "refer_image", "url": b64(PNG), "id": "image_2"},
        ],
        "settings": {"resolution": "720p", "duration": 6, "aspect_ratio": "9:16"},
        "options": {"watermark_info": {"enabled": False}},
    }
    assert [poll.full_url for poll in polls] == [POLL_URL] * 2
    assert all(poll.get_header("Authorization") == "Bearer test-key" for poll in polls)
    assert fetch.full_url == VIDEO_URL
    assert streams(video) == ["video"]


def test_a_prompt_alone_leaves_the_aspect_ratio_to_the_model(api):
    KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))

    body = sent_body(api)
    assert body["contents"] == [{"type": "prompt", "text": f"A mug\n{SILENCE}"}]
    assert body["settings"] == {"resolution": "720p", "duration": 3}


def test_returns_the_video_without_its_soundtrack(api):
    video = KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))

    assert streams(CLIP) == ["video", "audio"]
    assert streams(video) == ["video"]
    assert mp4_shape(video) == (2.0, 64, 36)


def test_a_soundtrack_is_described_and_kept_with_the_lines_voices(api):
    sound = VideoSound(
        lines=(SpokenLine("Mara", "Excuse me.", 1.5, voice="v-mara"),
               SpokenLine("The narrator", "She never came back.", on_screen=False, voice="v-narrator")),
        effects=(TimedSound("A door slams", 2, 1),),
    )
    video = KlingVideoClient(MODEL).generate(VideoInput("A mug", 3, sound=sound))

    [prompt, *voices] = sent_body(api)["contents"]
    assert prompt["text"] == (
        'A mug\nSoundtrack: At 1.5s, Mara says using @voice_1: "Excuse me." The narrator, heard over the picture, '
        'says using @voice_2: "She never came back." At 2s: A door slams (about 1s). No other sound: no background '
        "ambience or music."
    )
    assert voices == [
        {"type": "voice", "voice_id": "v-mara", "id": "voice_1"},
        {"type": "voice", "voice_id": "v-narrator", "id": "voice_2"},
    ]
    assert streams(video) == ["video", "audio"]


def test_more_voices_than_it_takes_are_refused_before_calling(api):
    lines = tuple(SpokenLine(f"Speaker {n}", "Hi.", voice=f"v-{n}") for n in range(4))
    with pytest.raises(ValueError, match="at most 3 voices"):
        KlingVideoClient(MODEL).generate(VideoInput("A crowd", 3, sound=VideoSound(lines=lines)))
    assert not api.requests


def test_lists_the_preset_and_custom_voices(monkeypatch, api_key):
    answers = {
        "/v1/general/presets-voices": [
            {"task_id": "1", "task_status": "succeed", "task_result": {"voices": [
                {"voice_id": "v-laura", "voice_name": "Laura", "trial_url": "https://kling.example/laura.wav",
                 "owned_by": "kling"},
            ]}},
        ],
        "/v1/general/custom-voices": [
            {"task_id": "2", "task_status": "succeed", "task_result": {"voices": [
                {"voice_id": "v-mara", "voice_name": "Mara", "owned_by": "12345"},
            ]}},
        ],
    }
    asked = []

    def get(key, path, query=None):
        asked.append((path, query))
        return answers[path]

    monkeypatch.setattr(kling_api, "get", get)
    assert KlingVideoClient(MODEL).voices() == [
        Voice("v-laura", "Laura", "Preset", sample_url="https://kling.example/laura.wav"),
        Voice("v-mara", "Mara", "Custom voice"),
    ]
    assert asked[0] == ("/v1/general/presets-voices", {"pageNum": 1, "pageSize": 500})


def test_the_model_takes_ten_images_with_the_first_frame():
    assert MODEL.supports_first_frame
    assert MODEL.max_reference_images == 9
    assert MODEL.clip_seconds == tuple(range(3, 31))


def test_a_clip_from_a_keyframe_is_sent_no_reference_images():
    # With reference images, Kling treats the first frame as one more reference and opens elsewhere (see its notes).
    assert not MODEL.supports_references_with_first_frame


def test_a_webp_image_is_refused_before_calling(api):
    with pytest.raises(ValueError, match="JPEG and PNG"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3, reference_images=(WEBP,)))
    assert not api.requests


def test_a_failed_task_says_why(api):
    api.statuses = [task("failed", message="Failure to pass the risk control system")]

    with pytest.raises(kling_api.KlingApiError, match="task-1 failed without a video: Failure to pass the risk"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))
    assert VIDEO_URL not in [request.full_url for request in api.requests]


def test_a_clip_that_cant_be_downloaded_still_reports_what_it_used(api, clock, monkeypatch):
    answered = urllib.request.urlopen

    def without_the_file(request, timeout):
        if request.full_url == VIDEO_URL:
            raise urllib.error.HTTPError(VIDEO_URL, 404, "Not Found", Message(), Response(b""))
        return answered(request, timeout)

    monkeypatch.setattr(urllib.request, "urlopen", without_the_file)
    client = KlingVideoClient(MODEL)

    with pytest.raises(kling_api.KlingApiError, match="couldn't be downloaded: its server answered HTTP 404"):
        client.generate(VideoInput("A mug", 5))
    # Kling made it, so it's paid for.
    assert client.usage == {"seconds": 5}


def test_a_failed_task_reports_nothing_used(api):
    api.statuses = [task("failed", message="Failure to pass the risk control system")]
    client = KlingVideoClient(MODEL)
    with pytest.raises(kling_api.KlingApiError):
        client.generate(VideoInput("A mug", 5))
    assert client.usage is None


def test_a_task_that_runs_too_long_is_given_up_on(api, monkeypatch):
    clock = iter([0.0, kling_api.TASK_TIMEOUT_SECONDS + 1])
    monkeypatch.setattr(kling_api.time, "monotonic", lambda: next(clock))

    with pytest.raises(kling_api.KlingApiError, match="didn't finish in 1800 s"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))


def test_a_refused_request_gives_the_apis_message_and_code(monkeypatch):
    refusing(monkeypatch, 400, answer(None, code=1201, message="duration value '31' is invalid"))

    with pytest.raises(kling_api.KlingApiError, match=r"\(HTTP 400\): duration value '31' is invalid \(code 1201\)"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 31))


def test_a_refusal_in_a_successful_answer_is_an_error(monkeypatch):
    refused = json_response(answer(None, code=1102, message="Account balance not enough"))
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: refused)

    with pytest.raises(kling_api.KlingApiError, match=r"refused the request: Account balance not enough \(code 1102\)"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))


def test_says_when_the_api_isnt_reachable(monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(kling_api.KlingApiError, match="isn't reachable: Name or service not known"):
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))


def test_without_a_key_says_where_to_set_it(api, monkeypatch):
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        KlingVideoClient(MODEL).generate(VideoInput("A mug", 3))
    assert caught.value.message == "Kling's API key isn't set. Add it in Settings to use its models."
    assert not api.requests


def package(status, total, left, ends, name="Video pack"):
    return {
        "resource_pack_name": name, "resource_pack_id": "1", "resource_pack_type": "decreasing_total",
        "total_quantity": total, "remaining_quantity": left, "invalid_time": ends, "status": status,
    }


def test_the_plan_is_the_packages_in_use(monkeypatch):
    asked = []

    def fake_urlopen(request, timeout):
        asked.append(request.full_url)
        return json_response(answer({"code": 0, "msg": "success", "resource_pack_subscribe_infos": [
            package("online", 100.0, 40.0, 1_800_000_000_000, "Pack A"),
            package("online", 50.0, 50.0, 1_790_000_000_000, "Pack B"),
            package("runOut", 64.0, 0.0, 1_700_000_000_000, "Old pack"),
        ]}))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    plan = KlingVideoClient(MODEL).subscription()

    assert plan == Subscription(
        "Pack A, Pack B", 150.0, used=60.0, ends_at=datetime.fromtimestamp(1_790_000_000, UTC)
    )
    [url] = asked
    assert url.startswith(f"{kling_api.API_URL}/account/costs?start_time=") and "&end_time=" in url


def test_without_a_package_in_use_the_plan_allows_nothing():
    assert packages_plan([package("runOut", 64.0, 0.0, 1_700_000_000_000)]) == Subscription(
        "no package in use", 0, used=0
    )
