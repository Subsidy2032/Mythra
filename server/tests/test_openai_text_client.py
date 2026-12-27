import base64
import io
import json
import urllib.request

import pytest
from conftest import PASSING, met, use_api_keys

from server.clients.base_client import BaseClient
from server.clients.errors import RateLimit
from server.clients.openai_client import openai_api, openai_text_client
from server.clients.openai_client.openai_text_client import MAX_OUTPUT_TOKENS, MAX_SECONDS, OpenAITextClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType

[ASTRA] = OpenAITextClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n the bar"


class Response(io.BytesIO):
    """An HTTP response with a JSON body, as urlopen returns it."""

    def __init__(self, answer):
        super().__init__(json.dumps(answer).encode())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


def answer(*content, status="completed", usage=None, incomplete=None):
    return {
        "model": "gpt-6.3-astra", "status": status, "incomplete_details": incomplete,
        "output": [{"type": "reasoning", "summary": []},
                   {"type": "message", "role": "assistant", "content": list(content)}],
        "usage": usage or {"input_tokens": 1200, "input_tokens_details": {"cached_tokens": 200}, "output_tokens": 300},
    }


def text(value):
    return {"type": "output_text", "text": value, "annotations": []}


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    use_api_keys(monkeypatch, openai="test-key")


@pytest.fixture
def respond(monkeypatch):
    """Answers every request with the answer set on it, recording each request's JSON body."""

    class Fake:
        sent: list[dict] = []
        reply = answer(text('{"room": {}}'))

    def fake_urlopen(request, timeout):
        assert request.full_url == "https://api.openai.com/v1/responses"
        Fake.sent.append(json.loads(request.data))
        return Response(Fake.reply)

    Fake.sent = []
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return Fake


def test_registered_for_openai_text_and_reads_images():
    assert BaseClient.get_client_class("openai", ModelType.TEXT) is OpenAITextClient
    assert (ASTRA.id, ASTRA.max_reference_images) == ("gpt-6.3-astra", 20)


def test_the_images_go_before_the_prompt_and_reasoning_follows_the_request(respond):
    client = OpenAITextClient(ASTRA)
    assert client.generate(TextInput("Build the set", reasoning=True, images=(PNG,))) == '{"room": {}}'
    assert respond.sent == [{
        "model": "gpt-6.3-astra",
        "input": [{"role": "user", "content": [
            {"type": "input_text", "text": "Image 1:"},
            {"type": "input_image", "detail": "high",
             "image_url": f"data:image/png;base64,{base64.b64encode(PNG).decode()}"},
            {"type": "input_text", "text": "Build the set"},
        ]}],
        "reasoning": {"effort": "high"},
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "background": True,
        "store": False,
    }]
    # The cached part of the input is billed apart.
    assert client.usage == {"input_tokens": 1000, "cache_read_tokens": 200, "output_tokens": 300}

    client.generate(TextInput("Suggest a name"))
    assert respond.sent[-1]["reasoning"] == {"effort": "low"}


def test_a_refusal_a_cut_off_reply_and_no_text_fail(respond):
    client = OpenAITextClient(ASTRA)
    respond.reply = answer({"type": "refusal", "refusal": "I can't help with that."})
    with pytest.raises(openai_api.OpenAIApiError, match="declined the request: I can't help") as refused:
        client.generate(TextInput("Build the set"))
    assert refused.value.kind == "refused"
    # Billed anyway, so the usage is reported.
    assert client.usage is not None

    respond.reply = answer(text('{"room"'), status="incomplete", incomplete={"reason": "max_output_tokens"})
    with pytest.raises(openai_api.OpenAIApiError, match="cut off \\(max_output_tokens\\)"):
        client.generate(TextInput("Build the set"))

    respond.reply = answer()
    with pytest.raises(openai_api.OpenAIApiError, match="gave no text"):
        client.generate(TextInput("Build the set"))


def test_a_background_response_is_asked_for_until_its_done(monkeypatch):
    """The API answers at once with the response's ID, and it's asked for until it's done; one that runs too long is
    cancelled."""
    requests = []
    answers = iter([
        {"id": "resp_1", "model": "gpt-6.3-astra", "status": "queued"},
        {"id": "resp_1", "model": "gpt-6.3-astra", "status": "in_progress"},
        answer(text("The set")) | {"id": "resp_1"},
    ])

    def fake_urlopen(request, timeout):
        requests.append((request.get_method(), request.full_url.removeprefix("https://api.openai.com/v1")))
        return Response(next(answers))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(openai_text_client.time, "sleep", lambda seconds: None)
    client = OpenAITextClient(ASTRA)
    assert client.generate(TextInput("Build the set")) == "The set"
    assert requests == [("POST", "/responses"), ("GET", "/responses/resp_1"), ("GET", "/responses/resp_1")]
    assert client.usage == {"input_tokens": 1000, "cache_read_tokens": 200, "output_tokens": 300}

    # Past the longest it may run, it's cancelled, and the call fails saying so.
    running = {"id": "resp_2", "model": "gpt-6.3-astra", "status": "in_progress"}
    calls = []

    def still_running(request, timeout):
        calls.append((request.get_method(), request.full_url.removeprefix("https://api.openai.com/v1")))
        return Response(running)

    monkeypatch.setattr(urllib.request, "urlopen", still_running)
    times = iter([0, 0, MAX_SECONDS + 1])
    monkeypatch.setattr(openai_text_client.time, "monotonic", lambda: next(times))
    with pytest.raises(openai_api.OpenAIApiError, match="didn't finish within 30 minutes") as stopped:
        openai_text_client.finished(running, "test-key")
    assert stopped.value.kind == "failed"
    assert calls == [("GET", "/responses/resp_2"), ("POST", "/responses/resp_2/cancel")]


@pytest.mark.parametrize("error", [
    openai_api.OpenAIApiError("busy", "HTTP 429", rate_limit=RateLimit(retry_after=MAX_SECONDS * 2)),
    openai_api.OpenAIApiError("invalid", "HTTP 404"),
], ids=["rate limit", "not found"])
def test_a_background_response_given_up_on_is_cancelled(monkeypatch, error):
    calls = []

    def get(path, key):
        calls.append(("GET", path))
        raise error

    monkeypatch.setattr(openai_api, "get", get)
    monkeypatch.setattr(openai_api, "post", lambda path, body, key, submits: calls.append(("POST", path, submits)))
    monkeypatch.setattr(openai_text_client.time, "sleep", lambda seconds: None)
    with pytest.raises(type(error), match=str(error)):
        openai_text_client.finished({"id": "resp_3", "status": "queued"}, "test-key")
    assert calls == [("GET", "/responses/resp_3"), ("POST", "/responses/resp_3/cancel", False)]


@pytest.fixture
def background(monkeypatch, clock):
    """Has every look at a background response meet a problem, the first times looks or all of them, until it's done;
    the requests are recorded, with their timeouts."""

    def start(problem, times: int | None = None):
        requests = []

        def fake_urlopen(request, timeout):
            path = request.full_url.removeprefix("https://api.openai.com/v1")
            requests.append((request.get_method(), path, timeout))
            if request.get_method() == "POST":
                return Response({"id": "resp_1", "model": "gpt-6.3-astra", "status": "queued"})
            looks = [method for method, _, _ in requests].count("GET")
            if times is None or looks <= times:
                return met(problem)
            return Response(answer(text("The set")) | {"id": "resp_1"})

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        return requests

    return start


@pytest.mark.parametrize("problem", PASSING)
def test_a_background_response_is_kept_through_a_failure_that_passes(background, clock, problem):
    requests = background(PASSING[problem], 1)
    client = OpenAITextClient(ASTRA)

    assert client.generate(TextInput("Build the set")) == "The set"

    assert client.usage == {"input_tokens": 1000, "cache_read_tokens": 200, "output_tokens": 300}
    # Submitted once and never cancelled. Only the submission is waited for longer than a minute.
    look = ("GET", "/responses/resp_1", 60)
    assert requests == [("POST", "/responses", 300), look, look]
    assert clock.slept == [3, 10]


def test_a_background_response_whose_looks_always_fail_is_cancelled_after_5_minutes(background, clock):
    requests = background(PASSING["HTTP 503"])

    with pytest.raises(openai_api.OpenAIApiError, match="HTTP 503"):
        OpenAITextClient(ASTRA).generate(TextInput("Build the set"))

    assert [request for request in requests if request[0] == "POST"] == [
        ("POST", "/responses", 300), ("POST", "/responses/resp_1/cancel", 60),
    ]
    assert clock.now == 303


def test_a_failed_or_cancelled_response_fails(respond):
    client = OpenAITextClient(ASTRA)
    respond.reply = answer(status="failed") | {"error": {"code": "server_error", "message": "Something broke"}}
    with pytest.raises(openai_api.OpenAIApiError, match="failed: Something broke"):
        client.generate(TextInput("Build the set"))
    respond.reply = answer(status="cancelled")
    with pytest.raises(openai_api.OpenAIApiError, match="was cancelled"):
        client.generate(TextInput("Build the set"))
