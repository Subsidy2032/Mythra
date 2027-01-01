import io
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.message import Message
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import CutOffAnswer, use_api_keys

from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_music_client import ElevenLabsMusicClient
from server.clients.elevenlabs_client.elevenlabs_sound_client import ElevenLabsSoundClient
from server.clients.elevenlabs_client.elevenlabs_speech_client import MAX_CHARACTERS, ElevenLabsSpeechClient
from server.clients.errors import ProviderError
from server.clients.logged_client import Call, LoggedClient
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.payloads import AudioOutput, MusicInput, SoundInput, SpeechInput, Voice
from server.clients.usage import Size, Subscription
from server.constants.ai_platforms import ModelType
from server.production.audio import read_audio

[MODEL] = ElevenLabsSpeechClient.MODELS
[MUSIC_MODEL] = ElevenLabsMusicClient.MODELS
[SOUND_MODEL] = ElevenLabsSoundClient.MODELS
SPEECH = silent_mp3(2.5)
MUSIC = silent_mp3(30).data
SOUND = silent_mp3(4).data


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
def api_key(monkeypatch):
    """elevenlabs's API key is "test-key"."""
    use_api_keys(monkeypatch, elevenlabs="test-key")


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
    assert (MODEL.id, MODEL.supports_seed, MODEL.supports_voice_cloning, MODEL.supports_delivery) == (
        "eleven_v4", False, False, True
    )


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


@pytest.mark.parametrize("delivery, text", [
    ("whispering, out of breath", "[whispering, out of breath] I'm home."),
    # Brackets of its own would end the tag early, and the rest would be said aloud.
    ("[wry] tired", "[wry tired] I'm home."),
    (" ", "I'm home."),
])
def test_how_a_line_is_said_goes_before_it_as_an_audio_tag(api, delivery, text):
    api.answers["/v1/text-to-speech/voice-1"] = SPEECH.data

    ElevenLabsSpeechClient(MODEL).generate(SpeechInput("I'm home.", "voice-1", delivery))

    assert api.sent[0][2]["text"] == text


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
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        ElevenLabsSpeechClient(MODEL).generate(SpeechInput("Hi", "voice"))
    assert caught.value.message == "ElevenLabs's API key isn't set. Add it in Settings to use its models."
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


def test_a_line_that_is_cut_off_is_recorded_as_a_failed_call(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: CutOffAnswer())
    calls = []

    with pytest.raises(ProviderError) as raised:
        LoggedClient(ElevenLabsSpeechClient(MODEL), on_call=calls.append).generate(SpeechInput("I'm home.", "voice-1"))

    assert raised.value.kind == "busy"
    # Not as one refused before anything was made: it may have been charged for.
    assert calls == [Call(MODEL, {}, ok=False, refusal=None)]


@pytest.mark.parametrize("client", [ElevenLabsSpeechClient(MODEL), ElevenLabsMusicClient(MUSIC_MODEL),
                                    ElevenLabsSoundClient(SOUND_MODEL)], ids=["speech", "music", "sound"])
def test_the_plan_is_the_accounts_tier_and_its_credits(api, client):
    # Every model's calls are priced from the plan, whichever client is asked.
    api.answers["/v1/user/subscription"] = [{
        "tier": "creator", "character_limit": 100000, "character_count": 5,
        "next_character_count_reset_unix": 1798761600,
    }]

    plan = client.subscription()

    assert plan == Subscription("creator", 100000, used=5, renews_at=datetime(2027, 1, 1, tzinfo=UTC))
    assert plan.left == 99995
    assert client.meters() == ("credits",)


# Music


def test_registered_for_elevenlabs_music():
    assert BaseClient.get_client_class("elevenlabs", ModelType.MUSIC) is ElevenLabsMusicClient
    assert (MUSIC_MODEL.id, MUSIC_MODEL.max_seconds, MUSIC_MODEL.supports_seed,
            MUSIC_MODEL.supports_audio_reference) == ("music_v2_5", 300, False, False)


def test_composes_instrumental_music_as_long_as_asked(api):
    api.answers["/v1/music"] = MUSIC

    music = ElevenLabsMusicClient(MUSIC_MODEL).generate(MusicInput("Sparse piano, slow build", 12.5))

    assert music == MUSIC
    request, url, body, timeout = api.sent[0]
    assert parse_qs(url.query) == {"output_format": [elevenlabs_api.OUTPUT_FORMAT]}
    assert request.get_header("Xi-api-key") == "test-key"
    assert body == {"prompt": "Sparse piano, slow build", "music_length_ms": 12500, "model_id": "music_v2_5",
                    "force_instrumental": True}
    assert timeout == elevenlabs_api.MUSIC_TIMEOUT_SECONDS


def test_music_shorter_than_the_shortest_track_is_made_3_seconds_long(api):
    api.answers["/v1/music"] = MUSIC
    client = ElevenLabsMusicClient(MUSIC_MODEL)
    client.generate(MusicInput("Sting", 1))

    assert api.sent[0][2]["music_length_ms"] == 3000
    assert client.usage == {"credits": 45}
    assert client.expected_usage(Size(seconds=1)) == {"credits": 45}


def test_music_reports_the_credits_elevenlabs_says_it_cost(api):
    api.answers["/v1/music"] = (MUSIC, {"character-cost": "480"})
    client = ElevenLabsMusicClient(MUSIC_MODEL)
    client.generate(MusicInput("Piano", 30))

    assert client.usage == {"credits": 480.0}


def test_without_the_header_music_costs_15_credits_a_second(api):
    api.answers["/v1/music"] = MUSIC
    client = ElevenLabsMusicClient(MUSIC_MODEL)
    client.generate(MusicInput("Piano", 30))

    assert client.usage == {"credits": 450}
    assert client.expected_usage(Size(chars=5, seconds=30)) == {"credits": 450}


# Sound effects


def test_registered_for_elevenlabs_sound():
    assert BaseClient.get_client_class("elevenlabs", ModelType.SOUND) is ElevenLabsSoundClient
    assert (SOUND_MODEL.id, SOUND_MODEL.max_seconds, SOUND_MODEL.supports_seed) == (
        "eleven_text_to_sound_v3", 30, False)


@pytest.mark.parametrize("loop", [False, True])
def test_makes_a_sound_as_long_as_asked_looping_when_asked(api, loop):
    api.answers["/v1/sound-generation"] = SOUND

    sound = ElevenLabsSoundClient(SOUND_MODEL).generate(SoundInput("Rain on a tin roof", 4, loop=loop))

    assert sound == SOUND
    request, url, body, timeout = api.sent[0]
    assert parse_qs(url.query) == {"output_format": [elevenlabs_api.OUTPUT_FORMAT]}
    assert request.get_header("Xi-api-key") == "test-key"
    assert body == {"text": "Rain on a tin roof", "duration_seconds": 4, "loop": loop,
                    "model_id": "eleven_text_to_sound_v3"}
    assert timeout == elevenlabs_api.TIMEOUT_SECONDS


def test_a_sound_shorter_than_the_shortest_is_made_half_a_second_long(api):
    api.answers["/v1/sound-generation"] = SOUND
    client = ElevenLabsSoundClient(SOUND_MODEL)
    client.generate(SoundInput("Click", 0.2))

    assert api.sent[0][2]["duration_seconds"] == 0.5
    assert client.usage == {"credits": 20}


def test_a_sound_reports_the_credits_elevenlabs_says_it_cost(api):
    api.answers["/v1/sound-generation"] = (SOUND, {"character-cost": "150"})
    client = ElevenLabsSoundClient(SOUND_MODEL)
    client.generate(SoundInput("Thunder", 4))

    assert client.usage == {"credits": 150.0}


def test_without_the_header_a_sound_costs_40_credits_a_second(api):
    api.answers["/v1/sound-generation"] = SOUND
    client = ElevenLabsSoundClient(SOUND_MODEL)
    client.generate(SoundInput("Thunder", 4))

    assert client.usage == {"credits": 160}
    assert client.expected_usage(Size(chars=7, seconds=4)) == {"credits": 160}
