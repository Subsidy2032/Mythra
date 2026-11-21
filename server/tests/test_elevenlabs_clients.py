import io
import json
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from server import config
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_speech_client import MAX_CHARACTERS, ElevenLabsSpeechClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.usage import Subscription
from server.constants.ai_platforms import ModelType
from server.production.audio import read_audio

[MODEL] = ElevenLabsSpeechClient.MODELS
SPEECH = silent_mp3(2.5)


class Response(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        super().__init__(data)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture(autouse=True)
def api_key(monkeypatch, tmp_path):
    """ELEVENLABS_API_KEY set to "test-key", and an empty .env instead of the repo's."""
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")


@pytest.fixture
def api(monkeypatch):
    """Replaces ElevenLabs with recording each request and answering from answers: by path, bytes or a list of JSON
    pages handed out in turn, or (bytes, headers)."""
    sent = []
    answers: dict[str, bytes | list[dict] | tuple[bytes, dict[str, str]]] = {}

    def fake_urlopen(request, timeout):
        url = urlsplit(request.full_url)
        sent.append((request, url, None if request.data is None else json.loads(request.data), timeout))
        answer = answers[url.path]
        if isinstance(answer, list):
            return Response(json.dumps(answer.pop(0)).encode())
        if isinstance(answer, tuple):
            return Response(*answer)
        return Response(answer)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return SimpleNamespace(sent=sent, answers=answers)


def test_registered_for_elevenlabs_speech():
    assert BaseClient.get_client_class("elevenlabs", ModelType.SPEECH) is ElevenLabsSpeechClient
    assert (MODEL.id, MODEL.supports_seed, MODEL.supports_voice_cloning) == ("eleven_v4", False, False)


def test_speaks_the_line_in_the_voice_as_mp3(api):
    api.answers["/v1/text-to-speech/voice-1"] = SPEECH.data

    audio = ElevenLabsSpeechClient(MODEL).generate(SpeechInput("I'm home.", "voice-1"))

    # As long as the MP3 reads, as an uploaded voice take's length is read.
    assert audio == AudioOutput(SPEECH.data, read_audio(SPEECH.data)[1])
    request, url, body, timeout = api.sent[0]
    assert request.full_url.startswith(f"{elevenlabs_api.API_URL}/v1/text-to-speech/voice-1?")
    assert parse_qs(url.query) == {"output_format": [elevenlabs_api.OUTPUT_FORMAT]}
    assert request.get_header("Xi-api-key") == "test-key"
    assert body == {"text": "I'm home.", "model_id": "eleven_v4"}
    assert timeout == elevenlabs_api.TIMEOUT_SECONDS


def test_a_line_too_long_for_one_request_is_refused_before_calling(api):
    with pytest.raises(ValueError, match="at most 10000 characters"):
        ElevenLabsSpeechClient(MODEL).generate(SpeechInput("a" * (MAX_CHARACTERS + 1), "voice"))
    assert not api.sent


def test_lists_every_page_of_voices(api):
    api.answers["/v2/voices"] = [
        {"voices": [{"voice_id": "bella", "name": "Bella", "description": "Warm and bright",
                     "labels": {"accent": "british"}, "preview_url": "https://cdn.example/bella.mp3"}],
         "has_more": True, "next_page_token": "page2"},
        {"voices": [{"voice_id": "roger", "name": "Roger", "description": None,
                     "labels": {"accent": "american", "age": "middle aged", "gender": "male"}, "preview_url": None}],
         "has_more": False, "next_page_token": None},
    ]

    voices = ElevenLabsSpeechClient(MODEL).voices()

    assert voices == [
        Voice("bella", "Bella", "Warm and bright", "https://cdn.example/bella.mp3"),
        # Without a description, its labels describe it.
        Voice("roger", "Roger", "american, middle aged, male", None),
    ]
    queries = [parse_qs(url.query) for _, url, _, _ in api.sent]
    assert queries == [{"page_size": ["100"]}, {"page_size": ["100"], "next_page_token": ["page2"]}]


def refusing(monkeypatch, code, detail):
    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"detail": detail}).encode())
        raise urllib.error.HTTPError(request.full_url, code, "Refused", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def test_a_refusal_gives_elevenlabs_message(monkeypatch):
    refusing(monkeypatch, 401, {"status": "missing_permissions",
                                "message": "The API key you used is missing the permission voices_read"})

    with pytest.raises(elevenlabs_api.ElevenLabsApiError, match=r"\(HTTP 401\): .*missing the permission voices_read"):
        ElevenLabsSpeechClient(MODEL).voices()


def test_an_invalid_request_lists_its_problems(monkeypatch):
    refusing(monkeypatch, 422, [{"loc": ["body", "text"], "msg": "Field required", "type": "missing"}])

    with pytest.raises(elevenlabs_api.ElevenLabsApiError, match=r"\(HTTP 422\): Field required"):
        ElevenLabsSpeechClient(MODEL).generate(SpeechInput("Hi", "voice"))


def test_says_when_elevenlabs_isnt_reachable(monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(elevenlabs_api.ElevenLabsApiError, match="isn't reachable: Name or service not known"):
        ElevenLabsSpeechClient(MODEL).generate(SpeechInput("Hi", "voice"))


def test_without_a_key_says_where_to_set_it(api, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY")

    with pytest.raises(MissingApiKeyError, match=r"Set ELEVENLABS_API_KEY in \.env to use elevenlabs models"):
        ElevenLabsSpeechClient(MODEL).generate(SpeechInput("Hi", "voice"))
    assert not api.sent


def test_reports_the_credits_elevenlabs_says_a_line_cost(api):
    api.answers["/v1/text-to-speech/voice-1"] = (SPEECH.data, {"character-cost": "7"})
    client = ElevenLabsSpeechClient(MODEL)
    client.generate(SpeechInput("I'm home.", "voice-1"))

    assert client.usage == {"credits": 7.0}


def test_without_the_header_a_line_costs_a_credit_a_character(api):
    api.answers["/v1/text-to-speech/voice-1"] = SPEECH.data
    client = ElevenLabsSpeechClient(MODEL)
    client.generate(SpeechInput("I'm home.", "voice-1"))

    assert client.usage == {"credits": 9}


def test_the_plan_is_the_accounts_tier_and_its_credits(api):
    api.answers["/v1/user/subscription"] = [{"tier": "creator", "character_limit": 100000, "character_count": 5}]

    assert ElevenLabsSpeechClient(MODEL).subscription() == Subscription("creator", 100000)
