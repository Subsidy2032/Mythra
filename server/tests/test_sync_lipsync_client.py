import io
import json
import urllib.error
import urllib.request
from email import policy
from email.message import Message
from email.parser import BytesParser
from types import SimpleNamespace

import pytest
from conftest import use_api_keys
from test_assembly import damaged_m4a, encoded
from test_line_start import tone_wav

from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.clients.payloads import LipSyncInput
from server.clients.sync_client import sync_api
from server.clients.sync_client.sync_lipsync_client import SyncLipSyncClient
from server.clients.usage import Size
from server.clients.video_files import video_length
from server.constants.ai_platforms import ModelType

SYNC_3, PRO, DRAFT = SyncLipSyncClient.MODELS
VIDEO = mp4(64, 36, (200, 40, 40), panning(64, 36, 4))
AUDIO = silent_mp3(2.5).data
OUTPUT_URL = "https://cdn.sync.so/output/gen-1.mp4"


class Response(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def status(state, **fields):
    return {"id": "gen-1", "status": state, "model": "lipsync-2-pro", **fields}


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    """sync's API key is "test-key"."""
    use_api_keys(monkeypatch, sync="test-key")


@pytest.fixture
def api(monkeypatch):
    """Replaces sync.so: creating a job answers PENDING, each status request the next of statuses, and the output URL
    the lip-synced video."""
    fake = SimpleNamespace(requests=[], statuses=[status("PROCESSING"), status("COMPLETED", outputUrl=OUTPUT_URL)])

    def fake_urlopen(request, timeout):
        url = request.full_url
        fake.requests.append(request)
        if url == OUTPUT_URL:
            return Response(b"lip-synced video")
        if url == f"{sync_api.API_URL}/generate":
            return Response(json.dumps(status("PENDING")).encode())
        return Response(json.dumps(fake.statuses.pop(0)).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return fake


def form(request) -> dict:
    """A multipart request's parts, by name: file name, media type and contents."""
    message = BytesParser(policy=policy.HTTP).parsebytes(
        f"Content-Type: {request.get_header('Content-type')}\r\n\r\n".encode() + request.data
    )
    return {
        part.get_param("name", header="content-disposition"): (
            part.get_filename(), part.get_content_type(), part.get_payload(decode=True)
        )
        for part in message.iter_parts()
    }


def test_registered_for_sync_lipsync():
    assert BaseClient.get_client_class("sync", ModelType.LIPSYNC) is SyncLipSyncClient
    assert [model.id for model in SyncLipSyncClient.MODELS] == ["sync-3", "lipsync-2-pro", "lipsync-2"]


def test_sends_the_video_and_voice_then_waits_and_downloads_the_result(api):
    output = SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))

    assert output == b"lip-synced video"
    create, *polls, fetch = api.requests
    assert create.get_header("X-api-key") == "test-key"
    # Cloudflare in front of sync.so refuses Python's default user agent.
    assert {request.get_header("User-agent") for request in api.requests} == {sync_api.USER_AGENT}
    assert form(create) == {
        "model": (None, "text/plain", b"lipsync-2-pro"),
        # The voice is padded with silence, so the clip keeps its length.
        "options": (None, "text/plain", json.dumps({"sync_mode": "silence"}).encode()),
        "video": ("video.mp4", "video/mp4", VIDEO),
        "audio": ("audio.mp3", "audio/mpeg", AUDIO),
    }
    assert [poll.full_url for poll in polls] == [f"{sync_api.API_URL}/generate/gen-1?wait=true&timeout=10"] * 2
    assert all(poll.get_header("X-api-key") == "test-key" for poll in polls)
    assert fetch.full_url == OUTPUT_URL


def test_a_voice_whose_header_gives_no_length_is_sent_too(api):
    flac = encoded("flac", "flac", 1)
    # The lower 36 bits of these 8 bytes count its samples.
    stream = flac[:21] + bytes([flac[21] & 0xF0]) + bytes(4) + flac[26:]
    SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, stream))
    assert form(api.requests[0])["audio"] == ("audio.flac", "audio/flac", stream)


@pytest.mark.parametrize(("voice", "why"), [
    (damaged_m4a(2, good=0.25), "The file is damaged"), (tone_wav(0), "can't be read as sound"),
], ids=["damaged", "empty"])
def test_a_voice_that_cant_be_used_is_refused_before_its_sent(api, voice, why):
    with pytest.raises(ValueError, match=why):
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, voice))
    assert api.requests == []


@pytest.mark.parametrize(("model", "model_id"), [(SYNC_3, b"sync-3"), (DRAFT, b"lipsync-2")])
def test_each_model_is_asked_for_by_its_id_with_the_same_options(api, model, model_id):
    SyncLipSyncClient(model).generate(LipSyncInput(VIDEO, AUDIO))
    sent = form(api.requests[0])
    assert sent["model"][2] == model_id
    assert sent["options"][2] == json.dumps({"sync_mode": "silence"}).encode()


def test_a_marked_speaker_is_sent_as_a_pixel_on_their_face_in_the_first_frame(api):
    # VIDEO is 64x36.
    SyncLipSyncClient(SYNC_3).generate(LipSyncInput(VIDEO, AUDIO, speaker=(0.5, 0.25)))

    assert json.loads(form(api.requests[0])["options"][2]) == {
        "sync_mode": "silence",
        "active_speaker_detection": {"auto_detect": False, "frame_number": 0, "coordinates": [32, 9]},
    }


def test_a_speaker_found_in_each_frame_is_sent_as_their_boxes(api):
    boxes = ((10, 5, 30, 25), None, (12, 5, 32, 25))
    SyncLipSyncClient(SYNC_3).generate(LipSyncInput(VIDEO, AUDIO, speaker_boxes=boxes))

    assert json.loads(form(api.requests[0])["options"][2]) == {
        "sync_mode": "silence",
        "active_speaker_detection": {
            "auto_detect": False,
            "bounding_boxes": [[10, 5, 30, 25], None, [12, 5, 32, 25]],
        },
    }


def test_sync_models_follow_faces_of_40_pixels_and_more():
    assert {model.min_face_pixels for model in SyncLipSyncClient.MODELS} == {40}


def test_a_speaker_on_the_frames_edge_is_its_last_pixel(api):
    SyncLipSyncClient(SYNC_3).generate(LipSyncInput(VIDEO, AUDIO, speaker=(1.0, 1.0)))

    coordinates = json.loads(form(api.requests[0])["options"][2])["active_speaker_detection"]["coordinates"]
    assert coordinates == [63, 35]


def test_a_failed_job_says_why(api):
    api.statuses = [status("FAILED", error="No face found in the video", errorCode="generation_no_face_detected")]

    with pytest.raises(sync_api.SyncApiError, match=r"gen-1 failed: No face found in the video \(generation_no_face"):
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))
    assert OUTPUT_URL not in [request.full_url for request in api.requests]


def test_a_job_that_runs_too_long_is_given_up_on(api, monkeypatch):
    clock = iter([0.0, sync_api.JOB_TIMEOUT_SECONDS + 1])
    # The client's own clock: decoding the voice reads the process's.
    monkeypatch.setattr(sync_api, "time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda seconds: None))

    with pytest.raises(sync_api.SyncApiError, match="didn't finish"):
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))


def test_audio_that_isnt_audio_is_refused_before_calling(api):
    with pytest.raises(ValueError, match="isn't MP3, WAV"):
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, b"not audio"))
    assert not api.requests


def test_a_refused_request_gives_the_apis_message(monkeypatch):
    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"message": "Free plan videos can be at most 15 seconds"}).encode())
        raise urllib.error.HTTPError(request.full_url, 422, "Unprocessable", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(sync_api.SyncApiError, match=r"\(HTTP 422\): Free plan videos can be at most 15 seconds"):
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))


def test_a_speaker_it_cant_follow_is_refused_saying_what_to_change(monkeypatch):
    def refuse(request, timeout):
        said = ("options.active_speaker_detection: point (871, 199) on video frame 0 picks the face [853, 169, 888, "
                "218] (centre 871, 194), which is too small for the speaker model to track")
        body = io.BytesIO(json.dumps({"message": said}).encode())
        raise urllib.error.HTTPError(request.full_url, 422, "Unprocessable", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(sync_api.SyncApiError) as raised:
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO, speaker=(0.68, 0.28)))
    # About the shot's picture, not a request Mythra built wrong: the person is told what to change, in Mythra's words.
    assert raised.value.kind == "refused"
    assert raised.value.message == (
        "sync.so refused to make this: it couldn't follow the speaker's face in the video (it may be too small, or "
        "turned away). Change what it's asked for and try again."
    )
    assert "too small for the speaker model to track" in str(raised.value)


def test_other_refused_requests_stay_a_problem_in_mythra(monkeypatch):
    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"message": "options.sync_mode must be one of loop, bounce, cut_off"}).encode())
        raise urllib.error.HTTPError(request.full_url, 422, "Unprocessable", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(sync_api.SyncApiError) as raised:
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))
    assert raised.value.kind == "invalid"


def test_without_a_key_says_where_to_set_it(api, monkeypatch):
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        SyncLipSyncClient(PRO).generate(LipSyncInput(VIDEO, AUDIO))
    assert caught.value.message == "sync.so's API key isn't set. Add it in Settings to use its models."
    assert not api.requests


def test_a_finished_job_reports_the_frames_it_made(api):
    client = SyncLipSyncClient(PRO)
    client.generate(LipSyncInput(VIDEO, AUDIO))

    length = video_length(VIDEO)
    assert length is not None and length[1] > 0
    assert client.usage == {"frames": length[1]}


def test_estimates_frames_at_the_video_models_rate():
    assert SyncLipSyncClient(PRO).expected_usage(Size(seconds=4)) == {"frames": 96}
