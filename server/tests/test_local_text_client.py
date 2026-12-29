import http.client
import io
import json
import threading
import urllib.error
import urllib.request
from email.message import Message

import pytest
from conftest import PROVIDERS_WORDS, Clock, http_error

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


GONE = (
    "The local text model can't be used right now: it runs on Ollama, which isn't answering at MYTHRA_OLLAMA_URL. "
    "Start Ollama (with compose.gpu.yaml: docker compose up -d ollama), or correct the address if it's elsewhere, and "
    "try again."
)


def use_address(monkeypatch, address):
    settings = get_settings().model_copy(update={"mythra_ollama_url": address})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: settings)


def failing(monkeypatch, error):
    def fail(request, timeout):
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", fail)


def refused(model) -> ollama_text.OllamaError:
    with pytest.raises(ollama_text.OllamaError) as caught:
        LocalTextClient(model).generate(TextInput("Write a scene"))
    return caught.value


def test_a_model_not_pulled_says_how_to_pull_it(model, monkeypatch):
    def refuse(request, timeout):
        body = io.BytesIO(json.dumps({"error": "model 'qwen3.5:9b' not found"}).encode())
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(
        ollama_text.OllamaError, match=r"not found; pull it with: .*ollama pull qwen3\.5:9b"
    ) as caught:
        LocalTextClient(model).generate(TextInput("Write a scene"))
    assert caught.value.kind == "setup"
    assert caught.value.message == (
        "The local text model can't be used right now: Ollama doesn't have qwen3.5:9b yet; pull it with: ollama pull "
        "qwen3.5:9b (or with compose.gpu.yaml: docker compose exec ollama ollama pull qwen3.5:9b). Then try again."
    )


def test_says_when_ollama_isnt_reachable(model, monkeypatch):
    use_address(monkeypatch, "http://gpu-box:11434")
    failing(monkeypatch, urllib.error.URLError("Connection refused"))

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    # The address is for the log: everyone who can run a step sees the message.
    assert "gpu-box" not in error.message
    assert str(error) == "Ollama at http://gpu-box:11434 isn't reachable: Connection refused"


@pytest.mark.parametrize(("problem", "said"), [
    (ConnectionResetError("Connection reset by peer"), "isn't reachable: Connection reset by peer"),
    # Both a ConnectionResetError and a BadStatusLine: Ollama stopped while it was writing.
    (http.client.RemoteDisconnected("closed without response"), "isn't reachable: closed without response"),
    (http.client.IncompleteRead(b'{"mess'), "stopped partway through its answer: IncompleteRead(6 bytes read)"),
], ids=["reset", "disconnected", "cut-short"])
def test_an_ollama_that_connected_and_gave_no_answer_is_busy(model, monkeypatch, problem, said):
    failing(monkeypatch, problem)

    error = refused(model)
    assert (error.kind, error.advice) == ("busy", None)
    assert str(error).endswith(said)


def refusal(status: int, body: bytes) -> urllib.error.HTTPError:
    return http_error(status, io.BytesIO(body))


TOO_SLOW = (
    "The local text model can't be used right now: it took too long to answer, so it was given up on. That can happen "
    "while something else uses the GPU: try again in a few minutes. If it keeps happening, the model may be running on "
    "the CPU, which is much slower (see docs/local-models.md), or be too slow for this machine: choose another text "
    "model."
)


# A proxy that gave up after its own time says nothing of how slow the model is.
PROXY_WAITED = (
    "The local text model can't be used right now: a proxy between Mythra and its Ollama stopped waiting for the "
    "answer. Check that Ollama is running, and that the proxy waits long enough, since writing a scene can take "
    "minutes (see docs/local-models.md). Then try again."
)


@pytest.mark.parametrize(("problem", "message", "said"), [
    (TimeoutError("timed out"), TOO_SLOW, "didn't answer in time"),
    (refusal(504, b"<html>Gateway Time-out</html>"), PROXY_WAITED, "answered HTTP 504"),
    (refusal(524, b"<html>A timeout occurred</html>"), PROXY_WAITED, "answered HTTP 524"),
], ids=["timed-out", "proxy-504", "proxy-524"])
def test_an_answer_that_took_too_long_says_what_else_it_can_be(model, monkeypatch, problem, message, said):
    use_address(monkeypatch, "http://gpu-box:11434")
    failing(monkeypatch, problem)

    error = refused(model)
    assert (error.kind, error.message, error.rate_limit) == ("busy", message, None)
    assert str(error) == f"Ollama at http://gpu-box:11434 {said}"


@pytest.mark.parametrize(("status", "body"), [
    (404, b"404 page not found, says the other server"),
    (404, b'{"error": "Not Found, says the other server", "path": "/api/chat"}'),
    (405, b"405 method not allowed, says the other server"),
    (405, b'{"error": "Method Not Allowed, says the other server"}'),
    (307, b""),
    (400, b"<html>Bad Request, says the other server</html>"),
    (401, b"<html>Log in, says the other server</html>"),
    (403, b""),
    (502, b"<html>Bad Gateway, says the other server</html>"),
    (503, b""),
    # conftest's own body, whose "error" is an object, as other providers' are.
    (404, None),
], ids=["404-text", "404-json", "405-text", "405-json", "307", "400-html", "401-html", "403-empty", "502-html",
        "503-empty", "error-object"])
def test_a_refusal_that_isnt_ollamas_says_to_check_the_address(model, monkeypatch, status, body):
    use_address(monkeypatch, "http://gpu-box:11434/ollama")
    failing(monkeypatch, http_error(status) if body is None else refusal(status, body))

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    # The status is for the log, without the other server's words.
    assert str(error) == f"Ollama at http://gpu-box:11434/ollama answered HTTP {status}"
    for words in ("says the other server", PROVIDERS_WORDS):
        assert words not in error.message and words not in str(error)


@pytest.mark.parametrize(("status", "kind"), [
    (400, "invalid"), (403, "setup"), (429, "busy"), (500, "busy"), (502, "busy"), (503, "busy"),
])
def test_ollamas_own_refusals_go_by_their_status(model, monkeypatch, status, kind):
    failing(monkeypatch, refusal(status, b'{"error": "llama runner process has terminated"}'))

    error = refused(model)
    assert (error.kind, error.advice) == (kind, None)
    assert str(error) == "Ollama refused qwen3.5:9b: llama runner process has terminated"
    assert "llama runner" not in error.message


@pytest.mark.parametrize("status", [429, 500])
def test_a_failure_without_ollamas_words_is_busy(model, monkeypatch, status):
    # Ollama can fail without a word.
    failing(monkeypatch, refusal(status, b""))

    error = refused(model)
    assert (error.kind, error.advice) == ("busy", None)
    assert str(error) == f"Ollama refused qwen3.5:9b: HTTP {status}"


@pytest.mark.parametrize("problem", [
    http.client.IncompleteRead(b'{"err'), ConnectionResetError("Connection reset by peer"), TimeoutError("timed out"),
], ids=["cut-short", "reset", "timed-out"])
def test_a_refusal_cut_short_is_told_by_its_code(model, monkeypatch, problem):
    class CutShort(io.BytesIO):
        def read(self, *args):
            raise problem

    failing(monkeypatch, urllib.error.HTTPError("url", 500, "Internal Server Error", Message(), CutShort()))

    error = refused(model)
    assert (error.kind, str(error)) == ("busy", "Ollama refused qwen3.5:9b: HTTP 500")


@pytest.mark.parametrize("address", ["", "ollama", "http://ollama:port"], ids=["blank", "no-scheme", "bad-port"])
def test_a_bad_address_is_told_as_ollama_not_answering(model, monkeypatch, address):
    # The real urllib refuses each before reaching for the network. The exact message has no address in it.
    use_address(monkeypatch, address)

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error).startswith(f"Ollama at {address} gave no answer to read: ")


@pytest.mark.parametrize(("address", "shown"), [
    ("http://user:secret@gpu-box:11434/", "http://gpu-box:11434"),
    ("http://user:secret@gpu-box", "http://gpu-box"),
    ("https://secret@gpu-box:11434/ollama", "https://gpu-box:11434/ollama"),
    ("http://user:p@ss:secret@[::1]:11434", "http://[::1]:11434"),
    ("user:secret@gpu-box:11434", "gpu-box:11434"),
    ("//user:secret@gpu-box", "//gpu-box"),
], ids=["with-a-port", "no-port", "only-a-name", "an-at-in-it", "no-scheme", "no-scheme-name"])
def test_an_address_with_a_password_isnt_asked_and_is_logged_without_it(model, monkeypatch, address, shown):
    use_address(monkeypatch, address)
    asked = []

    def fail(request, timeout):
        asked.append(request.full_url)
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", fail)

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error).startswith(f"Ollama at {shown} can't be asked: ")
    assert "secret" not in str(error)
    assert asked == []
    # Nothing of urllib's, which quotes the address it refuses, comes with it.
    assert error.__cause__ is None


@pytest.mark.parametrize(("address", "shown"), [
    ("http://user:secret@gpu-box:11434", "http://gpu-box:11434"),
    ("http:/user:secret@gpu-box", "http:/gpu-box"),
    ("http://gpu-box:11434", "http://gpu-box:11434"),
    ("http://[::1]:11434", "http://[::1]:11434"),
    ("http://[fe80::1%25eth0]:11434", "http://[fe80::1%25eth0]:11434"),
    # An @ after the host is part of the path or the query.
    ("http://gpu-box:11434/a@b", "http://gpu-box:11434/a@b"),
    ("http://gpu-box:11434?key=a@b", "http://gpu-box:11434?key=a@b"),
    ("http://gpu-box:11434#a@b", "http://gpu-box:11434#a@b"),
    ("", ""),
    ("ollama", "ollama"),
    ("http://ollama:port", "http://ollama:port"),
], ids=["a-password", "one-slash", "none", "ipv6", "ipv6-zone", "at-in-path", "at-in-query", "at-in-fragment", "blank",
        "no-scheme", "bad-port"])
def test_only_a_user_name_and_password_before_the_host_are_left_out(address, shown):
    assert ollama_text._without_login(address) == shown


@pytest.mark.parametrize("problem", [
    b"<html>not Ollama</html>", b'{"status": "ok"}', b"[]", http.client.BadStatusLine("not HTTP"),
], ids=["not-json", "other-json", "a-list", "not-http"])
def test_an_answer_that_isnt_ollamas_is_told_as_ollama_not_answering(model, monkeypatch, problem):
    def respond(request, timeout):
        if isinstance(problem, Exception):
            raise problem
        return Response(problem)

    monkeypatch.setattr(urllib.request, "urlopen", respond)

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert "gave no answer to read: " in str(error)
    # The first line of an answer that isn't HTTP is the other server's words.
    assert "not HTTP" not in str(error)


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


class Listing(Response):
    """Ollama's list of the models it has, from the address that answered."""

    def __init__(self, url: str, *tags: str) -> None:
        super().__init__(json.dumps({"models": [{"name": tag} for tag in tags]}).encode())
        self.url = url


def test_asks_ollama_which_models_it_has(monkeypatch):
    asked = []

    def answer(url, timeout):
        asked.append((url, timeout))
        return Listing(url, "qwen3.5:9b", "another:1b")

    monkeypatch.setattr(urllib.request, "urlopen", answer)

    assert ollama_text._ask_pulled() == {"qwen3.5:9b", "another:1b"}
    assert asked == [(f"{get_settings().mythra_ollama_url}/api/tags", ollama_text.LIST_SECONDS)]


def test_an_address_with_spaces_around_it_isnt_taken_for_one_that_redirects(monkeypatch):
    use_address(monkeypatch, " http://gpu-box:11434/ ")
    # The address that answers, as urllib gives it: without spaces.
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda url, timeout: Listing(urllib.request.Request(url).full_url, "qwen3.5:9b")
    )

    assert ollama_text._ask_pulled() == {"qwen3.5:9b"}


def test_an_address_that_redirects_is_no_answer(monkeypatch):
    # The list comes all the same, from where it was sent on to, but a step's request wouldn't follow.
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda url, timeout: Listing("https://gpu-box/api/tags", "qwen3.5:9b")
    )

    assert ollama_text._ask_pulled() is None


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


def test_an_address_with_a_password_isnt_asked_which_models_it_has(monkeypatch):
    use_address(monkeypatch, "http://user:secret@gpu-box:11434")
    asked = []

    def answer(url, timeout):
        asked.append(url)
        return Listing(url, "qwen3.5:9b")

    monkeypatch.setattr(urllib.request, "urlopen", answer)

    assert ollama_text._ask_pulled() is None
    assert asked == []


def test_a_blank_address_is_no_answer(monkeypatch):
    # The real urlopen refuses it before reaching for the network.
    blank = get_settings().model_copy(update={"mythra_ollama_url": ""})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: blank)

    assert ollama_text._ask_pulled() is None
