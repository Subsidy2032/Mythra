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


def not_asked(wrong: str) -> str:
    """What the log says of an address that isn't asked, after the first thing wrong with it. It has no address."""
    return (
        f"Ollama can't be asked: the address in MYTHRA_OLLAMA_URL {wrong}. It has to be http:// or https://, then a "
        "host's name or IP address (an IPv6 one in square brackets), then maybe a :port and a /path of letters, "
        "digits, '.', '_', '~' and '-', and nothing else (see docs/local-models.md). It isn't shown here, since it may "
        "hold a password"
    )


NO_ADDRESS = not_asked("has no address in it")
HAS_AT = not_asked("has an @ in it, as one with a user name or password does, and Mythra sends neither")
NO_SCHEME = not_asked("doesn't begin with http:// or https://")
HAS_QUERY = not_asked("has a ? or a # in it, which can't be used: a request's path is added to the address's end")
NOT_PLAIN = not_asked("doesn't have just a host, a port in digits (65535 at most) and a path after the //")

# What every user name and password in these addresses is made of. None of the fixed words has it.
MARK = "zq7hunter"


@pytest.fixture
def asked(monkeypatch):
    """Replaces Ollama with one that can't be reached, recording where a step's request, or the one for the list of
    models, was sent."""
    sent = []

    def fail(request, timeout):
        sent.append(request if isinstance(request, str) else request.full_url)
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    return sent


@pytest.mark.parametrize(("address", "said"), [
    ("", NO_ADDRESS), ("ollama", NO_SCHEME), ("http://ollama:port", NOT_PLAIN),
], ids=["blank", "no-scheme", "bad-port"])
def test_a_bad_address_is_told_as_ollama_not_answering(model, monkeypatch, asked, address, said):
    # None is asked, and the log's words have no address in them.
    use_address(monkeypatch, address)

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error) == said
    assert asked == []


@pytest.mark.parametrize(("address", "said"), [
    # A password with a "/", a "?" or a "#" in it, which reads as the start of a path.
    (f"http://{MARK}:{MARK}/{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}:{MARK}?{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}:{MARK}#{MARK}@gpu-box:11434", HAS_AT),
    (f"https://{MARK}:{MARK}/{MARK}@gpu-box", HAS_AT),
    (f"{MARK}:{MARK}/{MARK}@gpu-box:11434", HAS_AT),
    # And an @ before it.
    (f"http://{MARK}:{MARK}@{MARK}/{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}:{MARK}@{MARK}?{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}:{MARK}@{MARK}#{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}@example.com:{MARK}/{MARK}@gpu-box:11434", HAS_AT),
    # Something before the scheme, or a scheme that's mistyped.
    (f'"http://{MARK}:{MARK}@gpu-box:11434"', HAS_AT),
    (f"'http://{MARK}:{MARK}@gpu-box:11434'", HAS_AT),
    (f"MYTHRA_OLLAMA_URL=http://{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    (f"\ufeffhttp://{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    (f"<http://{MARK}:{MARK}@gpu-box:11434>", HAS_AT),
    (f"URL:http://{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    (f"http//{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    (f"http: //{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    # An @ that isn't written as one: urllib decodes the first, and the others are other characters.
    (f"http://{MARK}:{MARK}%40gpu-box:11434", NOT_PLAIN),
    (f"http://{MARK}:{MARK}\uff20gpu-box:11434", NOT_PLAIN),
    (f"http://{MARK}:{MARK}\ufe6bgpu-box:11434", NOT_PLAIN),
    # A user name and password written as they are.
    (f"http://{MARK}:{MARK}@gpu-box:11434/", HAS_AT),
    (f"http://{MARK}:{MARK}@gpu-box", HAS_AT),
    (f"https://{MARK}@gpu-box:11434/ollama", HAS_AT),
    (f"http://{MARK}:p@ss:{MARK}@[::1]:11434", HAS_AT),
    (f"{MARK}:{MARK}@gpu-box:11434", HAS_AT),
    (f"//{MARK}:{MARK}@gpu-box", HAS_AT),
], ids=[
    "slash-in-password", "question-mark-in-password", "hash-in-password", "slash-in-password-no-port",
    "slash-in-password-no-scheme", "at-then-slash", "at-then-question-mark", "at-then-hash", "email-as-user-name",
    "in-double-quotes", "in-single-quotes", "the-settings-name-first", "a-byte-order-mark-first", "in-angle-brackets",
    "url-colon-first", "no-colon-in-scheme", "a-space-in-scheme", "percent-40", "full-width-at", "small-at",
    "with-a-port", "no-port", "only-a-name", "an-at-in-it", "no-scheme", "no-scheme-name",
])
def test_an_address_that_isnt_plain_is_never_asked_or_shown(model, monkeypatch, asked, address, said):
    use_address(monkeypatch, address)

    error = refused(model)
    assert asked == []
    assert MARK not in str(error)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error) == said
    # Nothing of urllib's, which quotes the address it refuses, comes with it.
    assert error.__cause__ is None
    # Nor is it asked which models it has.
    assert ollama_text._ask_pulled() is None
    assert asked == []


@pytest.mark.parametrize(("address", "asked_at"), [
    ("http://127.0.0.1:11434", "http://127.0.0.1:11434"),
    ("http://ollama:11434", "http://ollama:11434"),
    ("http://host.docker.internal:11434", "http://host.docker.internal:11434"),
    ("http://gpu-box.tail1a2b3.ts.net:11434", "http://gpu-box.tail1a2b3.ts.net:11434"),
    ("http://gpu_box-1.lan:11434", "http://gpu_box-1.lan:11434"),
    ("http://GPU-BOX.Example.COM.:11434", "http://GPU-BOX.Example.COM.:11434"),
    ("http://gpu-box", "http://gpu-box"),
    ("https://host/ollama", "https://host/ollama"),
    ("http://gpu-box:11434/ollama/v1_2~a-b.c/", "http://gpu-box:11434/ollama/v1_2~a-b.c"),
    ("http://[::1]:11434", "http://[::1]:11434"),
    ("http://[fe80::1%25eth0]:11434", "http://[fe80::1%25eth0]:11434"),
    ("http://[::ffff:10.0.0.1]:11434", "http://[::ffff:10.0.0.1]:11434"),
    ("HTTP://gpu-box:11434", "HTTP://gpu-box:11434"),
    (" http://gpu-box:11434/ ", "http://gpu-box:11434"),
    ("http://gpu-box:65535", "http://gpu-box:65535"),
    ("http://gpu-box:0", "http://gpu-box:0"),
    # Only what could hold a password is refused: what's wrong with these is for urllib and the network to say.
    ("http://gpu..box:11434", "http://gpu..box:11434"),
    ("http://xn--gp-box-3ya:11434", "http://xn--gp-box-3ya:11434"),
], ids=[
    "ip", "name", "dotted-name", "long-name", "underscore", "upper-case-and-last-dot", "no-port", "https-and-path",
    "path-and-port", "ipv6", "ipv6-zone", "ipv6-with-ipv4", "upper-case-scheme", "spaces-and-slash", "highest-port",
    "port-0", "empty-part-in-name", "international-name-encoded",
])
def test_a_plain_address_is_asked_as_its_written(model, monkeypatch, address, asked_at):
    use_address(monkeypatch, address)
    asked = []

    def answer(request, timeout):
        if isinstance(request, str):
            asked.append(request)
            return Listing(request, "qwen3.5:9b")
        asked.append(request.full_url)
        return Response(json.dumps({"message": {"role": "assistant", "content": "a reply"}}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", answer)

    assert LocalTextClient(model).generate(TextInput("Write a scene")) == "a reply"
    assert ollama_text._ask_pulled() == {"qwen3.5:9b"}
    assert asked == [f"{asked_at}/api/chat", f"{asked_at}/api/tags"]


@pytest.mark.parametrize(("address", "said"), [
    ("   ", NO_ADDRESS),
    ("gpu-box:11434", NO_SCHEME),
    ("http//gpu-box:11434", NO_SCHEME),
    ("http:/gpu-box:11434", NO_SCHEME),
    ("//gpu-box:11434", NO_SCHEME),
    ('"http://gpu-box:11434"', NO_SCHEME),
    ("MYTHRA_OLLAMA_URL=http://gpu-box:11434", NO_SCHEME),
    ("\ufeffhttp://gpu-box:11434", NO_SCHEME),
    ("http\u017f://gpu-box:11434", NO_SCHEME),
    ("file:///srv/ollama", NO_SCHEME),
    ("ftp://gpu-box", NO_SCHEME),
    ("http://gpu-box:11434?key=abc", HAS_QUERY),
    ("http://gpu-box:11434/?key=abc", HAS_QUERY),
    ("http://gpu-box:11434/#frag", HAS_QUERY),
    ("http://gpu-box:11434/a@b", HAS_AT),
    ("http://", NOT_PLAIN),
    ("http://gpu-box:", NOT_PLAIN),
    ("http://gpu-box:+80", NOT_PLAIN),
    ("http://gpu-box:11_434", NOT_PLAIN),
    ("http://gpu-box:65536", NOT_PLAIN),
    ("http://gpu-box:99999", NOT_PLAIN),
    ("http://gpu box:11434", NOT_PLAIN),
    ("http://gp\u00fc-box:11434", NOT_PLAIN),
    ("http://[fe80::1%eth0]:11434", NOT_PLAIN),
    ("http://gpu-box:11434/a%20b", NOT_PLAIN),
    ("http://gpu-box:11434/a:b", NOT_PLAIN),
    ("http://gpu-box:11434/a;b", NOT_PLAIN),
    ("http://gpu-box:11434/a+b", NOT_PLAIN),
    ("http://gpu-box:11434/a\n/b", NOT_PLAIN),
], ids=[
    "only-spaces", "no-scheme", "no-colon-in-scheme", "one-slash", "no-scheme-name", "in-quotes",
    "the-settings-name-first", "a-byte-order-mark-first", "long-s-in-https", "a-file", "ftp", "query",
    "query-after-slash", "fragment", "at-in-path", "no-host", "empty-port", "signed-port", "underscore-in-port",
    "port-over-the-highest", "port-far-over", "space-in-name", "international-name", "zone-not-encoded",
    "percent-in-path", "colon-in-path", "semicolon-in-path", "plus-in-path", "line-break-in-path",
])
def test_what_the_address_may_not_be(model, monkeypatch, asked, address, said):
    use_address(monkeypatch, address)

    error = refused(model)
    assert (error.kind, error.message, str(error)) == ("setup", GONE, said)
    assert error.__cause__ is None
    assert ollama_text._ask_pulled() is None
    assert asked == []


def test_an_address_urllib_cant_read_is_told_in_its_words(model, monkeypatch, asked):
    # The real urllib refuses what's in the square brackets before anything is asked. What it quotes is the host,
    # which is in the log anyway.
    use_address(monkeypatch, "http://[::1::]:11434")

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error).startswith("Ollama at http://[::1::]:11434 gave no answer to read: ValueError: ")
    assert asked == []


def test_a_proxys_address_isnt_quoted(model, monkeypatch):
    # What http.client says of a proxy's address it can't read, or of one a redirect sent it on to, has a piece of it.
    use_address(monkeypatch, "http://gpu-box:11434")
    failing(monkeypatch, http.client.InvalidURL(f"nonnumeric port: '{MARK}'"))

    error = refused(model)
    assert (error.kind, error.message) == ("setup", GONE)
    assert str(error) == "Ollama at http://gpu-box:11434 gave no answer to read: InvalidURL"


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


def test_missing_when_the_address_isnt_one_to_ask(model, monkeypatch):
    use_address(monkeypatch, f"http://{MARK}:{MARK}@gpu-box:11434")
    monkeypatch.setattr(ollama_text, "pulled", lambda: pytest.fail("Ollama was asked which models it has"))

    # Neither the address nor what's wrong with it: everyone who can choose a model sees this.
    assert LocalTextClient.service_missing(model) == (
        "Not installed on this server: the local text model runs on Ollama, and the address in MYTHRA_OLLAMA_URL isn't "
        "one Mythra can ask. It has to be like http://host:11434, with no user name, password or ?query (see "
        "docs/local-models.md)"
    )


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
    # It isn't asked: the real urlopen is never called.
    blank = get_settings().model_copy(update={"mythra_ollama_url": ""})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: blank)

    assert ollama_text._ask_pulled() is None
