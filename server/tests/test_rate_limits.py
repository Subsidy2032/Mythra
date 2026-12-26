"""What a provider's 429 is read as, and asking again about a submitted task (server/clients/rate_limits.py): above all,
which refused requests may be asked for again from the start, since a wrong answer pays for something twice."""

import functools
import json
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO

import anthropic
import httpx2
import pytest
from conftest import rate_limited

from server.clients.anthropic_client.anthropic_client import AnthropicClient, claude, refusal
from server.clients.byteplus_client import modelark_api
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.errors import LONGEST_WAIT, ProviderError, RateLimit, duration
from server.clients.google_client import gemini_api
from server.clients.kling_client import kling_api
from server.clients.openai_client import openai_api, openai_text_client
from server.clients.rate_limits import asked_again, rate_limit_of, retry_after, wait_after
from server.clients.sync_client import sync_api

URL = "https://files.example/output.mp4"


# What an answer says


@pytest.mark.parametrize(("headers", "seconds"), [
    ({"Retry-After": "30"}, 30),
    ({"retry-after": "1.5"}, 1.5),
    ({"Retry-After-Ms": "2500", "Retry-After": "3"}, 2.5),
    ({"Retry-After-Ms": "soon", "Retry-After": "3"}, 3),
    # The clock says noon.
    ({"Retry-After": "Fri, 25 Dec 2026 12:02:00 GMT"}, 120),
    ({"Retry-After": "Fri, 25 Dec 2026 11:00:00 GMT"}, 0),
    ({"Retry-After": "0"}, 0),
    ({"Retry-After": "-5"}, None),
    ({"Retry-After": "nan"}, None),
    ({"Retry-After": "inf"}, None),
    ({"Retry-After": "a while"}, None),
    ({"Retry-After": ""}, None),
    ({}, None),
])
def test_how_long_an_answer_says_to_wait(clock, headers, seconds):
    clock.now = 0.0
    assert retry_after(httpx2.Headers(headers)) == seconds


def test_only_a_429_is_a_rate_limit(clock):
    headers = httpx2.Headers({"Retry-After": "30"})
    assert rate_limit_of(429, headers, nothing_made=True) == RateLimit(30, nothing_made=True)
    assert rate_limit_of(429, None, nothing_made=False) == RateLimit(None, nothing_made=False)
    assert rate_limit_of(503, headers, nothing_made=True) is None
    assert rate_limit_of(None, headers, nothing_made=True) is None


def test_only_a_busy_provider_has_a_rate_limit():
    limit = RateLimit(30, nothing_made=True)
    assert ProviderError("busy", "HTTP 429", rate_limit=limit).rate_limit == limit
    # An account out of credit answers 429 too, and waiting doesn't help it.
    assert ProviderError("setup", "HTTP 429", rate_limit=limit).rate_limit is None


@pytest.mark.parametrize(("seconds", "words"), [
    (0.2, "1 second"), (40, "40 seconds"), (119.5, "2 minutes"), (301, "6 minutes"), (3600, "60 minutes"),
    (7200, "2 hours"), (86000, "24 hours"),
])
def test_a_length_of_time_in_words_is_rounded_up(seconds, words):
    assert duration(seconds) == words


def test_a_wait_too_long_is_told_with_when_to_try_again():
    assert rate_limited(3600).message == (
        "Kit takes no more requests from Mythra's account for now. Try again in about 60 minutes."
    )
    assert rate_limited(LONGEST_WAIT).message == rate_limited().message == (
        "Kit is busy or can't be reached right now. Try again in a few minutes."
    )


# Waiting


def test_waits_double_with_each_refusal_in_a_row_then_end():
    assert [wait_after(refusals, RateLimit()) for refusals in range(1, 7)] == [10, 20, 40, 80, 160, None]
    assert wait_after(1, RateLimit(45)) == 45
    assert wait_after(4, RateLimit(45)) == 80
    assert wait_after(1, RateLimit(LONGEST_WAIT)) == LONGEST_WAIT
    assert wait_after(1, RateLimit(LONGEST_WAIT + 1)) is None


def asking(*answers):
    """A function that gives each answer in turn, raising the errors among them."""
    left = list(answers)

    def ask():
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return ask


def test_a_tasks_status_is_asked_again_after_each_rate_limit(clock):
    ask = asking(rate_limited(nothing_made=False), rate_limited(45, nothing_made=False), "done")
    assert asked_again(ask, 1800) == "done"
    assert clock.slept == [10, 45]


def test_its_asked_once_more_at_the_end_of_the_time_before_giving_up(clock):
    last = rate_limited(nothing_made=False)
    ask = asking(*[rate_limited(nothing_made=False)] * 4, last)
    with pytest.raises(ProviderError) as raised:
        asked_again(ask, 100)
    assert raised.value is last
    assert clock.slept == [10, 20, 40, 30]


def test_a_wait_past_the_time_left_isnt_begun(clock):
    with pytest.raises(ProviderError):
        asked_again(asking(rate_limited(101, nothing_made=False)), 100)
    assert clock.slept == []


def test_any_other_problem_isnt_asked_again(clock):
    with pytest.raises(ProviderError):
        asked_again(asking(ProviderError("busy", "HTTP 503")), 1800)
    assert clock.slept == []


# Which requests can be asked for again from the start

# An answer every provider's client reads as a rate limit: Kling's code, and the details Gemini's has.
SLOW_DOWN = {
    "code": 1302, "message": "Slow down",
    "error": {"message": "Slow down", "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"},
    ]},
}


@pytest.fixture
def refusing(monkeypatch, clock):
    """Refuses every request with a 429 that says to wait an hour, which nothing waits out, recording the requests."""
    requests = []

    def refuse(request, timeout):
        requests.append(request)
        headers = Message()
        headers["Retry-After"] = "3600"
        raise urllib.error.HTTPError(request.full_url, 429, "Refused", headers, BytesIO(json.dumps(SLOW_DOWN).encode()))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    return requests


@pytest.mark.parametrize("submit", [
    lambda: openai_api.post("/images/generations", {"model": "m"}, "key"),
    lambda: openai_api.post("/responses", {"model": "m"}, "key"),
    lambda: gemini_api.create_interaction({"model": "m"}, "key"),
    lambda: kling_api.create_task("key", "/omni-video/kling-4.0", {}),
    lambda: modelark_api.create_task("key", {}),
    lambda: modelark_api.generate_image("key", {}),
    lambda: sync_api.create_generation("key", {}, {}),
    lambda: elevenlabs_api.text_to_speech("key", "voice", {}),
    lambda: elevenlabs_api.compose_music("key", {}),
    lambda: elevenlabs_api.sound_effect("key", {}),
])
def test_a_refused_request_that_submits_made_nothing(refusing, submit):
    with pytest.raises(ProviderError) as raised:
        submit()
    assert raised.value.rate_limit == RateLimit(3600, nothing_made=True)
    assert [request.get_method() for request in refusing] == ["POST"]


@pytest.mark.parametrize("ask", [
    lambda: openai_api.get("/models", "key"),
    lambda: openai_text_client.finished({"id": "resp_1", "status": "queued"}, "key"),
    lambda: gemini_api.list_models("key"),
    lambda: kling_api.wait_for("key", {"id": "task-1", "status": "submitted"}),
    lambda: kling_api.get("key", "/v1/general/presets-voices"),
    lambda: kling_api.download(URL),
    lambda: modelark_api.wait_for("key", "task-1"),
    lambda: modelark_api.check_key("key"),
    lambda: modelark_api.download(URL),
    lambda: sync_api.wait_for("key", {"id": "gen-1", "status": "PENDING"}),
    lambda: sync_api.check_key("key"),
    lambda: sync_api.download(URL),
    lambda: elevenlabs_api.subscription("key"),
    lambda: elevenlabs_api.voices("key"),
])
def test_any_other_refused_request_may_be_about_something_paid_for(refusing, ask):
    with pytest.raises(ProviderError) as raised:
        ask()
    assert raised.value.rate_limit == RateLimit(3600, nothing_made=False)
    # An OpenAI response that's given up on is cancelled too.
    asked = [request for request in refusing if not request.full_url.endswith("/cancel")]
    assert [request.get_method() for request in asked] == ["GET"]


def test_a_refused_cancel_isnt_a_refused_submission(refusing):
    # It's a POST, as a submission is.
    with pytest.raises(ProviderError) as raised:
        openai_api.post("/responses/resp_1/cancel", {}, "key", submits=False)
    assert raised.value.rate_limit == RateLimit(3600, nothing_made=False)


# Asking again in place


class Response(BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


STATUSES = {
    "kling": (lambda: kling_api.wait_for("key", {"id": "task-1", "status": "submitted"}),
              {"code": 0, "data": [{"id": "task-1", "status": "succeeded"}]}),
    "modelark": (lambda: modelark_api.wait_for("key", "task-1"), {"id": "task-1", "status": "succeeded"}),
    "sync": (lambda: sync_api.wait_for("key", {"id": "gen-1", "status": "PENDING"}),
             {"id": "gen-1", "status": "COMPLETED"}),
    "openai": (lambda: openai_text_client.finished({"id": "resp_1", "status": "queued"}, "key"),
               {"id": "resp_1", "status": "completed"}),
}


def refused_first(monkeypatch, times: int, answer: bytes):
    """Refuses the first requests with a 429, then answers; the requests are recorded."""
    requests = []

    def respond(request, timeout):
        requests.append(request)
        if len(requests) <= times:
            raise urllib.error.HTTPError(request.full_url, 429, "Refused", Message(), Response(b"{}"))
        return Response(answer)

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    return requests


@pytest.mark.parametrize("provider", STATUSES)
def test_a_submitted_tasks_status_is_asked_again_in_place(monkeypatch, clock, provider):
    wait_for, done = STATUSES[provider]
    requests = refused_first(monkeypatch, 2, json.dumps(done).encode())

    result = wait_for()

    assert result["status"] in ("succeeded", "COMPLETED", "completed")
    assert [request.get_method() for request in requests] == ["GET"] * 3
    assert clock.slept[-2:] == [10, 20]


@pytest.mark.parametrize("provider", STATUSES)
def test_a_status_always_refused_is_given_up_on_after_the_tasks_30_minutes(monkeypatch, clock, provider):
    wait_for, _ = STATUSES[provider]
    refused_first(monkeypatch, 1000, b"")

    with pytest.raises(ProviderError) as raised:
        wait_for()

    assert raised.value.kind == "busy"
    assert raised.value.rate_limit is not None and not raised.value.rate_limit.nothing_made
    assert clock.now == 1800


@pytest.mark.parametrize("download", [kling_api.download, modelark_api.download, sync_api.download])
def test_a_finished_tasks_file_is_asked_for_again_for_a_few_minutes(monkeypatch, clock, download):
    refused_first(monkeypatch, 2, b"the video")
    assert download(URL) == b"the video"
    assert clock.slept == [10, 20]

    clock.now = 0.0
    refused_first(monkeypatch, 1000, b"")
    with pytest.raises(ProviderError, match="couldn't be downloaded"):
        download(URL)
    assert clock.now == LONGEST_WAIT


def test_a_file_that_isnt_there_isnt_asked_for_again(monkeypatch, clock):
    def missing(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), Response(b""))

    monkeypatch.setattr(urllib.request, "urlopen", missing)
    with pytest.raises(ProviderError) as raised:
        kling_api.download(URL)
    assert raised.value.rate_limit is None
    assert clock.slept == []


# Claude, through the real SDK


@pytest.fixture
def claude_api(monkeypatch):
    """Answers the SDK's requests with the response set on it, recording them, and what the SDK sleeps."""

    class Fake:
        response = httpx2.Response(200)
        requests: list[httpx2.Request] = []
        slept: list[float] = []

    def answer(request):
        Fake.requests.append(request)
        # A new one each time, since a response is read once.
        given = Fake.response
        return httpx2.Response(given.status_code, headers=given.headers, content=given.content)

    Fake.requests, Fake.slept = [], []
    http_client = httpx2.Client(transport=httpx2.MockTransport(answer))
    monkeypatch.setattr(anthropic, "Anthropic", functools.partial(anthropic.Anthropic, http_client=http_client))
    monkeypatch.setattr("anthropic._base_client.time.sleep", Fake.slept.append)
    return Fake


def write() -> None:
    params = {"model": "claude-opus-5-6", "max_tokens": 100, "messages": [{"role": "user", "content": "Write"}]}
    try:
        with claude("key").beta.messages.stream(**params) as stream:
            stream.get_final_message()
    except anthropic.APIStatusError as error:
        raise refusal(error, "claude-opus-5-6", submits=True) from error


def claude_error(type_, message="Refused", **more):
    return {"type": "error", "error": {"type": type_, "message": message, **more}}


def test_claudes_sdk_leaves_a_rate_limit_to_the_worker(claude_api):
    claude_api.response = httpx2.Response(429, headers={"retry-after": "3600"}, json=claude_error("rate_limit_error"))

    with pytest.raises(ProviderError) as raised:
        write()

    assert (raised.value.kind, raised.value.rate_limit) == ("busy", RateLimit(3600, nothing_made=True))
    assert (len(claude_api.requests), claude_api.slept) == (1, [])


def test_claudes_sdk_still_tries_again_when_the_api_is_overloaded(claude_api):
    claude_api.response = httpx2.Response(529, json=claude_error("overloaded_error"))

    with pytest.raises(ProviderError) as raised:
        write()

    assert (raised.value.kind, raised.value.rate_limit) == ("busy", None)
    assert (len(claude_api.requests), len(claude_api.slept)) == (3, 2)


def test_checking_claudes_key_doesnt_wait_for_a_rate_limit(claude_api):
    claude_api.response = httpx2.Response(429, headers={"retry-after": "60"}, json=claude_error("rate_limit_error"))

    with pytest.raises(ProviderError) as raised:
        AnthropicClient.check_key("key")

    assert (raised.value.kind, raised.value.rate_limit) == ("busy", RateLimit(60, nothing_made=False))
    assert (len(claude_api.requests), claude_api.slept) == (1, [])


def test_claudes_monthly_spend_cap_is_the_account_not_a_rate_limit(claude_api):
    capped = claude_error("rate_limit_error", details={"error_code": "enforced_spend_limit_reached"})
    claude_api.response = httpx2.Response(429, json=capped)

    with pytest.raises(ProviderError) as raised:
        write()

    assert (raised.value.kind, raised.value.out_of_credit, raised.value.rate_limit) == ("setup", True, None)


@pytest.mark.parametrize("type_", ["overloaded_error", "rate_limit_error"])
def test_an_error_partway_through_claudes_reply_is_busy_and_never_started_over(claude_api, type_):
    begun = {"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1},
    }}
    events = f"event: message_start\ndata: {json.dumps(begun)}\n\n" \
             f"event: error\ndata: {json.dumps(claude_error(type_))}\n\n"
    claude_api.response = httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=events.encode())

    with pytest.raises(ProviderError, match="stopped its reply to claude-opus-5-6") as raised:
        write()

    assert (raised.value.kind, raised.value.rate_limit) == ("busy", None)
    assert len(claude_api.requests) == 1
