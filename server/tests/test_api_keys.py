"""Providers' API keys: the secret key file (server/deployment/secret.py), the encrypted store
(server/deployment/keys.py), and each platform's check of a key (KeyCheck in server/clients/)."""

import io
import json
import stat
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from server.clients.anthropic_client.anthropic_client import AnthropicClient
from server.clients.api_keys import UnreadableApiKeyError
from server.clients.base_client import BaseClient
from server.clients.byteplus_client.byteplus_client import BytePlusClient
from server.clients.elevenlabs_client.elevenlabs_client import ElevenLabsClient
from server.clients.errors import ProviderError
from server.clients.google_client.google_client import GoogleClient
from server.clients.kling_client.kling_client import KlingClient
from server.clients.openai_client.openai_client import OpenAIClient
from server.clients.openrouter_client.openrouter_client import OpenRouterClient
from server.clients.sync_client.sync_client import SyncClient
from server.db.tables import ApiKeyRow
from server.deployment.keys import ApiKeyStore, UnknownKeyPlatformError
from server.deployment.secret import SecretKeyError, ensure_secret_key, read_secret_key

# The secret key file


def test_the_secret_key_file_is_made_once_and_kept(tmp_path):
    path = tmp_path / "secret" / "secret.key"

    assert ensure_secret_key(path) is True
    made = path.read_bytes()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert ensure_secret_key(path) is False
    assert path.read_bytes() == made
    assert list(path.parent.iterdir()) == [path]
    assert read_secret_key(path, tmp_path / "media").decrypt(Fernet(made).encrypt(b"kept")) == b"kept"


def test_a_secret_key_file_that_isnt_one_is_refused(tmp_path):
    path = tmp_path / "secret.key"
    path.write_text("not a key")

    with pytest.raises(SecretKeyError, match="isn't a secret key Mythra made"):
        ensure_secret_key(path)
    with pytest.raises(SecretKeyError, match="isn't a secret key Mythra made"):
        read_secret_key(path, tmp_path / "media")


def test_a_missing_secret_key_file_says_how_to_make_one(tmp_path):
    with pytest.raises(SecretKeyError, match=r"python -m server\.db\.upgrade makes one"):
        read_secret_key(tmp_path / "secret.key", tmp_path / "media")


def test_a_secret_key_file_inside_the_media_folder_is_refused(tmp_path):
    media = tmp_path / "media"
    ensure_secret_key(media / "secret.key")

    with pytest.raises(SecretKeyError, match="inside the media folder"):
        read_secret_key(media / "secret.key", media)


# The store


def test_a_key_is_kept_encrypted_and_shown_by_its_end(keys, users, db_sessions):
    user = users.create_user("keeper", "keeper-password")

    shown = keys.set("kling", "  kling-secret-1a2b \n", user_id=user.id)

    assert keys.key_for("kling") == "kling-secret-1a2b"
    assert (shown.platform, shown.readable, shown.hint, shown.updated_by) == ("kling", True, "1a2b", "keeper")
    with db_sessions() as session:
        stored = session.scalar(select(ApiKeyRow.ciphertext).where(ApiKeyRow.platform == "kling"))
    assert stored is not None and "kling-secret" not in stored
    assert keys.key_for("sync") is None
    assert keys.status() == {"kling": True}


def test_a_short_key_shows_nothing_of_itself(keys):
    assert keys.set("sync", "abcd5678").hint is None
    assert keys.set("sync", "abcd56789").hint == "6789"


def test_setting_a_key_again_replaces_it(keys):
    keys.set("kling", "first-key-0001")
    keys.set("kling", "second-key-0002")

    assert keys.key_for("kling") == "second-key-0002"
    assert list(keys.keys()) == ["kling"]


def test_a_key_saved_with_another_secret_cant_be_read(keys, db_sessions):
    ApiKeyStore(db_sessions, Fernet(Fernet.generate_key())).set("kling", "old-secret-key")

    assert keys.keys()["kling"].readable is False
    assert keys.status() == {"kling": False}
    with pytest.raises(UnreadableApiKeyError):
        keys.key_for("kling")


def test_what_a_key_cant_be(keys):
    with pytest.raises(ValueError, match="empty"):
        keys.set("kling", "   ")
    with pytest.raises(ValueError, match="space or a line break"):
        keys.set("kling", "two words")
    with pytest.raises(UnknownKeyPlatformError):
        keys.set("mock", "a-key-for-nothing")


def test_removing_a_key(keys):
    keys.set("kling", "kling-secret-1a2b")
    keys.delete("kling")

    assert keys.key_for("kling") is None
    keys.delete("kling")


def test_the_secret_is_read_from_its_file_when_first_needed(db_sessions, tmp_path):
    path = tmp_path / "secret.key"
    lazy = ApiKeyStore(db_sessions, secret_file=path, media_dir=tmp_path / "media")
    with pytest.raises(SecretKeyError):
        lazy.check()

    ensure_secret_key(path)
    lazy = ApiKeyStore(db_sessions, secret_file=path, media_dir=tmp_path / "media")
    lazy.check()
    lazy.set("kling", "kling-secret-1a2b")
    assert lazy.key_for("kling") == "kling-secret-1a2b"


# Testing a key with its provider


def test_testing_a_key_asks_its_provider(keys, monkeypatch):
    asked = []
    monkeypatch.setattr(KlingClient, "check_key", classmethod(lambda cls, key: asked.append(key)))
    keys.set("kling", "kling-secret-1a2b")

    assert keys.test("kling").works is True
    assert keys.test("kling", " typed-key ").works is True
    assert asked == ["kling-secret-1a2b", "typed-key"]


def test_a_key_the_provider_refuses(keys, monkeypatch):
    def refuse(cls, key):
        raise ProviderError("setup", "HTTP 401: bad key", provider="Kling")

    monkeypatch.setattr(KlingClient, "check_key", classmethod(refuse))

    result = keys.test("kling", "typo")

    assert (result.works, result.message) == (
        False, "Kling refused the key. Check that it was copied whole and is still active."
    )


def test_testing_needs_a_key(keys, db_sessions):
    with pytest.raises(ValueError, match="No key is set for Kling"):
        keys.test("kling")
    ApiKeyStore(db_sessions, Fernet(Fernet.generate_key())).set("kling", "old-secret-key")
    with pytest.raises(ValueError, match="Enter it again in Settings"):
        keys.test("kling")


# Each platform's check


class Response(io.BytesIO):
    headers: dict[str, str] = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture
def http(monkeypatch):
    """urlopen recording each request, and answering with answer: JSON, or an HTTP status to refuse with."""
    fake = SimpleNamespace(requests=[], answer={})

    def urlopen(request, timeout):
        fake.requests.append(request)
        if isinstance(fake.answer, int):
            body = io.BytesIO(json.dumps({"message": "refused"}).encode())
            raise urllib.error.HTTPError(request.full_url, fake.answer, "Refused", Message(), body)
        return Response(json.dumps(fake.answer).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return fake


@pytest.mark.parametrize(("client", "answer", "url", "header", "sent"), [
    (OpenAIClient, {"data": []}, "https://api.openai.com/v1/models", "Authorization", "Bearer typed-key"),
    (GoogleClient, {"models": []}, "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
     "X-goog-api-key", "typed-key"),
    (ElevenLabsClient, {"tier": "creator", "character_limit": 100}, "https://api.elevenlabs.io/v1/user/subscription",
     "Xi-api-key", "typed-key"),
    (OpenRouterClient, {"data": {"label": "sk-or"}}, "https://openrouter.ai/api/v1/key", "Authorization",
     "Bearer typed-key"),
    (KlingClient, {"code": 0, "data": []},
     "https://api-singapore.klingai.com/v1/general/presets-voices?pageNum=1&pageSize=1", "Authorization",
     "Bearer typed-key"),
], ids=["openai", "google", "elevenlabs", "openrouter", "kling"])
def test_a_key_is_checked_with_a_call_that_costs_nothing(http, client, answer, url, header, sent):
    http.answer = answer

    client.check_key("typed-key")

    [request] = http.requests
    assert (request.full_url, request.get_method(), request.get_header(header)) == (url, "GET", sent)


def test_an_elevenlabs_key_that_cant_read_the_plan_is_taken_with_a_note(monkeypatch, keys):
    body = {"detail": {"status": "missing_permissions", "message": "The API key is missing the permission user_read"}}

    def urlopen(request, timeout):
        answer = io.BytesIO(json.dumps(body).encode())
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", Message(), answer)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    assert ElevenLabsClient.check_key("scoped-key") is not None
    result = keys.test("elevenlabs", "scoped-key")
    assert result.works is True
    assert result.message.startswith("ElevenLabs took the key. It doesn't have the User: Read permission")


@pytest.mark.parametrize("client", [OpenAIClient, GoogleClient, ElevenLabsClient, KlingClient, BytePlusClient,
                                    OpenRouterClient, SyncClient], ids=lambda client: client.platform)
def test_a_refused_key_is_a_setup_problem(http, client):
    http.answer = 401
    with pytest.raises(ProviderError) as caught:
        client.check_key("typo")
    assert caught.value.kind == "setup"


@pytest.mark.parametrize(("client", "url", "header"), [
    (BytePlusClient, "https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks/cgt-mythra-key-check",
     "Authorization"),
    (SyncClient, "https://api.sync.so/v2/generate/00000000-0000-0000-0000-000000000000", "X-api-key"),
], ids=["byteplus", "sync"])
def test_a_task_that_doesnt_exist_means_the_key_was_taken(http, client, url, header):
    http.answer = 404

    client.check_key("typed-key")

    [request] = http.requests
    assert request.full_url == url
    assert "typed-key" in request.get_header(header)


def test_claudes_key_is_checked_by_listing_a_model(monkeypatch):
    asked = []

    class FakeClaude:
        def __init__(self, api_key, middleware):
            self.models = SimpleNamespace(list=lambda limit: asked.append((api_key, limit)))

    monkeypatch.setattr(anthropic, "Anthropic", FakeClaude)
    AnthropicClient.check_key("typed-key")
    assert asked == [("typed-key", 1)]


def test_a_key_claude_refuses_is_a_setup_problem(monkeypatch):
    response = httpx2.Response(401, request=httpx2.Request("GET", "https://api.anthropic.com/v1/models"))

    def refuse(limit):
        raise anthropic.AuthenticationError("invalid x-api-key", response=response, body=None)

    monkeypatch.setattr(anthropic, "Anthropic",
                        lambda **options: SimpleNamespace(models=SimpleNamespace(list=refuse)))
    with pytest.raises(ProviderError) as caught:
        AnthropicClient.check_key("typo")
    assert caught.value.kind == "setup"


def test_a_platforms_check_is_its_clients(monkeypatch):
    asked = []
    monkeypatch.setattr(KlingClient, "check_key", classmethod(lambda cls, key: asked.append(key)))

    check = BaseClient.key_check("kling")
    assert check is not None
    check("typed-key")
    assert asked == ["typed-key"]
