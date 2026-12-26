import http.client
import io
import json
import threading
import urllib.error
import urllib.request
from email.message import Message

import pytest
from conftest import Clock

from server.clients.base_client import BaseClient
from server.clients.local_client import ollama_text
from server.clients.local_client.local_text_client import WITHOUT_OLLAMA, LocalTextClient
from server.clients.payloads import TextInput
from server.config import get_settings
from server.constants.ai_platforms import Model, ModelType


@pytest.fixture
def model(store):
    """The local text model as seeded in the test database."""
    return store.load_catalog().model("local", "qwen3.5-9b")


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture
def requests(monkeypatch):
    """Replaces Ollama with recording each request and answering "a reply"."""
    sent = []

    def fake_urlopen(request, timeout):
        sent.append((request.full_url, json.loads(request.data), timeout))
        return Response(json.dumps({"message": {"role": "assistant", "content": "a reply"}}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return sent


def test_registered_for_local_text():
    assert BaseClient.get_client_class("local", ModelType.TEXT) is LocalTextClient


def test_needs_nothing_from_the_local_extra(model, missing_libraries):
    # Every library the other local clients need is missing, as on a release's ready-made images.
    local_clients = [client for client in BaseClient._registry.values() if client.platform == "local"]
    missing_libraries.update(name for client in local_clients for name in client.LIBRARIES)
    assert "torch" in missing_libraries

    LocalTextClient(model)
    assert BaseClient.not_installed("local", ModelType.TEXT) is None


def test_seeded_model_takes_a_seed(model):
    assert model.supports_seed


def test_asks_ollama_for_the_models_tag(model, requests):
    assert LocalTextClient(model).generate(TextInput("Write a scene", reasoning=True), seed=7) == "a reply"

    url, body, timeout = requests[0]
    assert url == f"{get_settings().mythra_ollama_url}/api/chat"
    assert body == {
        "model": "qwen3.5:9b",
        "messages": [{"role": "user", "content": "Write a scene"}],
        "stream": False,
        "think": True,
        "keep_alive": 0,
        "options": {"num_ctx": ollama_text.CONTEXT_TOKENS, "seed": 7},
    }
    assert timeout == ollama_text.TIMEOUT_SECONDS


def test_without_a_seed_sends_none(model, requests):
    LocalTextClient(model).generate(TextInput("Write a scene"))

    assert requests[0][1]["options"] == {"num_ctx": ollama_text.CONTEXT_TOKENS}


def test_thinks_only_when_asked_to_reason(model, requests):
    LocalTextClient(model).generate(TextInput("Suggest a title"))

    assert requests[0][1]["think"] is False


def test_a_model_not_pulled_says_how_to_pull_it(model, monkeypatch):
    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"error": "model 'qwen3.5:9b' not found"}).encode())
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(ollama_text.OllamaError, match=r"not found; pull it with: .*ollama pull qwen3\.5:9b"):
        LocalTextClient(model).generate(TextInput("Write a scene"))


def test_says_when_ollama_isnt_reachable(model, monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(ollama_text.OllamaError, match=r"at .* isn't reachable: Connection refused"):
        LocalTextClient(model).generate(TextInput("Write a scene"))


# Whether Ollama is there, where models are listed and chosen


def test_ready_when_ollama_has_the_model(model):
    assert LocalTextClient.service_missing(model) is None


def test_missing_when_ollama_isnt_answering(model, ollama):
    ollama.pulled = None

    assert LocalTextClient.service_missing(model) == WITHOUT_OLLAMA
    # The setting is named, not the address in it.
    assert "MYTHRA_OLLAMA_URL" in WITHOUT_OLLAMA and "docs/local-models.md" in WITHOUT_OLLAMA


def test_missing_when_the_model_isnt_pulled(model, ollama):
    ollama.pulled = frozenset({"another:1b"})

    assert LocalTextClient.service_missing(model) == (
        "Not installed on this server: Ollama doesn't have qwen3.5:9b yet; "
        "pull it with: ollama pull qwen3.5:9b (or with compose.gpu.yaml: docker compose exec ollama ollama pull "
        "qwen3.5:9b)"
    )


def test_a_model_the_client_doesnt_list_any_more_isnt_asked_about(ollama):
    # The catalog keeps a default whose client dropped it, and listing it mustn't fail.
    ollama.pulled = None

    assert LocalTextClient.service_missing(Model("local", "an-older-model", ModelType.TEXT)) is None


def test_calls_dont_go_by_it(model, ollama, requests):
    ollama.pulled = None

    assert LocalTextClient(model).generate(TextInput("Write a scene")) == "a reply"


@pytest.mark.parametrize(("before", "after"), [
    (None, frozenset({"qwen3.5:9b"})),
    (frozenset({"qwen3.5:9b"}), None),
], ids=["started", "stopped"])
def test_what_ollama_said_is_kept_for_a_few_seconds(before, after):
    clock = Clock()
    says = [before, after]
    asked = []

    def ask():
        asked.append(clock.now)
        return says[len(asked) - 1]

    models = ollama_text.PulledModels(ask, clock.monotonic, wait=None)

    assert models.tags() == before
    clock.now = ollama_text.KEPT_SECONDS - 0.5
    assert models.tags() == before
    assert asked == [0.0]
    clock.now = ollama_text.KEPT_SECONDS
    assert models.tags() == after
    assert asked == [0.0, ollama_text.KEPT_SECONDS]


def test_an_ollama_that_hangs_counts_as_not_answering():
    answer = threading.Event()

    def ask():
        answer.wait()
        return frozenset({"qwen3.5:9b"})

    try:
        assert ollama_text.PulledModels(ask, Clock().monotonic, wait=0).tags() is None
    finally:
        answer.set()


def test_asks_ollama_which_models_it_has(monkeypatch):
    asked = []

    def answer(url, timeout):
        asked.append((url, timeout))
        return Response(json.dumps({"models": [{"name": "qwen3.5:9b"}, {"name": "another:1b"}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", answer)

    assert ollama_text._ask_pulled() == {"qwen3.5:9b", "another:1b"}
    assert asked == [(f"{get_settings().mythra_ollama_url}/api/tags", ollama_text.LIST_SECONDS)]


@pytest.mark.parametrize("answer", [
    urllib.error.URLError("Connection refused"),
    TimeoutError("timed out"),
    http.client.BadStatusLine("not HTTP"),
    urllib.error.HTTPError("http://ollama/api/tags", 500, "Internal Server Error", Message(), None),
    b"<html>not Ollama</html>",
    b"{}",
    b"[]",
    b'{"models": null}',
], ids=["refused", "timed-out", "not-http", "http-500", "not-json", "no-models", "a-list", "null-models"])
def test_anything_but_a_list_of_models_is_no_answer(monkeypatch, answer):
    def respond(url, timeout):
        if isinstance(answer, Exception):
            raise answer
        return Response(answer)

    monkeypatch.setattr(urllib.request, "urlopen", respond)

    assert ollama_text._ask_pulled() is None


def test_a_blank_address_is_no_answer(monkeypatch):
    # The real urlopen refuses it before reaching for the network.
    blank = get_settings().model_copy(update={"mythra_ollama_url": ""})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: blank)

    assert ollama_text._ask_pulled() is None
