"""What a provider's 429 is read as, and asking again about a submitted task (server/clients/rate_limits.py): above all,
which refused requests may be asked for again from the start, since a wrong answer pays for something twice."""

import functools
import http.client
import json
import logging
import ssl
import urllib.error
import urllib.request
from email.message import Message
from io import BytesIO

import anthropic
import httpx2
import pytest
from conftest import PASSING, PROVIDERS_WORDS, Answer, http_error, met, rate_limited

from server.clients.anthropic_client.anthropic_client import AnthropicClient, claude, refusal
from server.clients.byteplus_client import modelark_api
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.errors import LONGEST_WAIT, ProviderError, RateLimit, duration
from server.clients.google_client import gemini_api
from server.clients.kling_client import kling_api
from server.clients.openai_client import openai_api, openai_text_client
from server.clients.openrouter_client import openrouter_api
from server.clients.rate_limits import (
    LONGEST_BRIEF_WAIT,
    asked_again,
    asking_briefly,
    rate_limit_of,
    retry_after,
    wait_after,
)
from server.clients.sync_client import sync_api
from server.logs import ROOT_LOGGER

# A signed link, as the providers give to what they made.
URL = "https://files.example/output.mp4?sig=secret"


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


def passing(detail: str = "HTTP 503") -> ProviderError:
    return ProviderError("busy", detail, passing=True)


def test_a_failure_that_passes_is_asked_again_for_5_minutes(clock):
    assert asked_again(asking(*[passing()] * 5, "done"), 1800) == "done"
    assert clock.slept == [10, 20, 40, 80, 150]

    clock.now, clock.slept = 0.0, []
    last = passing("the last")
    with pytest.raises(ProviderError) as raised:
        asked_again(asking(*[passing()] * 5, last), 1800)
    assert raised.value is last
    assert clock.now == LONGEST_WAIT


def test_a_failure_that_passes_isnt_asked_again_past_the_tasks_own_time(clock):
    last = passing("the last")
    with pytest.raises(ProviderError) as raised:
        asked_again(asking(*[passing()] * 4, last), 100)
    assert raised.value is last
    assert clock.slept == [10, 20, 40, 30]


def test_a_rate_limit_between_failures_starts_their_5_minutes_over(clock):
    ask = asking(passing(), rate_limited(290, nothing_made=False), passing(), "done")
    assert asked_again(ask, 1800) == "done"
    assert clock.slept == [10, 290, 40]


@pytest.mark.parametrize("problem", [passing(), rate_limited(nothing_made=False)], ids=["failure", "rate limit"])
def test_someone_waiting_on_the_page_is_kept_waiting_for_a_minute_at_most(clock, problem):
    with pytest.raises(ProviderError), asking_briefly():
        asked_again(asking(*[problem] * 4), 1800)
    assert clock.slept == [10, 20, 30]
    assert clock.now == LONGEST_BRIEF_WAIT

    # A job after it waits as long as ever.
    clock.now, clock.slept = 0.0, []
    assert asked_again(asking(*[problem] * 5, "done"), 1800) == "done"
    assert clock.slept[:4] == [10, 20, 40, 80]


def test_failures_of_both_kinds_share_the_minute_of_someone_waiting_on_the_page(clock):
    refused = rate_limited(nothing_made=False)
    with pytest.raises(ProviderError), asking_briefly():
        asked_again(asking(passing(), refused, passing(), refused), 1800)
    assert clock.now == LONGEST_BRIEF_WAIT


@pytest.mark.parametrize("error", [
    ProviderError("busy", "HTTP 409"),
    # Whatever the answer's status, its code says that asking again won't help.
    ProviderError("setup", "HTTP 503", passing=True),
    ProviderError("refused", "HTTP 500", passing=True),
    ProviderError("invalid", "HTTP 500", passing=True),
    ProviderError("failed", "HTTP 500", passing=True),
])
def test_any_other_problem_isnt_asked_again(clock, error):
    with pytest.raises(ProviderError):
        asked_again(asking(error), 1800)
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


# Every request that asks for something to be made.
SUBMISSIONS = [
    lambda: openai_api.post("/images/generations", {"model": "m"}, "key"),
    lambda: openai_api.post("/responses", {"model": "m"}, "key"),
    lambda: gemini_api.create_interaction({"model": "m"}, "key"),
    lambda: kling_api.create_task("key", "/omni-video/kling-4.0", {}),
    lambda: modelark_api.create_task("key", {}),
    lambda: modelark_api.generate_image("key", {}),
    lambda: openrouter_api.create_video("key", {}),
    lambda: sync_api.create_generation("key", {}, {}),
    lambda: elevenlabs_api.text_to_speech("key", "voice", {}),
    lambda: elevenlabs_api.compose_music("key", {}),
    lambda: elevenlabs_api.sound_effect("key", {}),
]


@pytest.mark.parametrize("submit", SUBMISSIONS)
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
    lambda: openrouter_api.wait_for("key", "job-1"),
    lambda: openrouter_api.check_key("key"),
    lambda: openrouter_api.download("key", URL),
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


@pytest.fixture
def meeting(monkeypatch, clock):
    """Has every request meet a problem, the first times requests or all of them, then get an answer; the requests are
    recorded, with when each was made."""

    def start(problem, times: int | None = None, answer: bytes = b""):
        requests = []

        def respond(request, timeout):
            requests.append((request.get_method(), request.full_url, clock.now))
            return met(problem) if times is None or len(requests) <= times else Answer(answer)

        monkeypatch.setattr(urllib.request, "urlopen", respond)
        return requests

    return start


@pytest.mark.parametrize("problem", PASSING)
@pytest.mark.parametrize("submit", SUBMISSIONS)
def test_a_request_that_submits_is_never_sent_again_after_a_failure_that_passes(meeting, clock, submit, problem):
    # It may have been taken, and paid for, all the same.
    requests = meeting(PASSING[problem])
    with pytest.raises(ProviderError) as raised:
        submit()
    assert [method for method, _, _ in requests] == ["POST"]
    assert clock.slept == []
    # Nor does the worker start its target over.
    assert (raised.value.kind, raised.value.rate_limit) == ("busy", None)


def test_a_refused_cancel_isnt_a_refused_submission(refusing):
    # It's a POST, as a submission is.
    with pytest.raises(ProviderError) as raised:
        openai_api.post("/responses/resp_1/cancel", {}, "key", submits=False)
    assert raised.value.rate_limit == RateLimit(3600, nothing_made=False)


# Asking again in place


DOWNLOADS = {
    "kling": kling_api.download,
    "modelark": modelark_api.download,
    "openrouter": functools.partial(openrouter_api.download, "key"),
    "sync": sync_api.download,
}
STATUSES = {
    "kling": (lambda: kling_api.wait_for("key", {"id": "task-1", "status": "submitted"}),
              {"code": 0, "data": [{"id": "task-1", "status": "succeeded"}]}),
    "modelark": (lambda: modelark_api.wait_for("key", "task-1"), {"id": "task-1", "status": "succeeded"}),
    "openrouter": (lambda: openrouter_api.wait_for("key", "job-1"), {"id": "job-1", "status": "completed"}),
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
            raise urllib.error.HTTPError(request.full_url, 429, "Refused", Message(), Answer(b"{}"))
        return Answer(answer)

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


@pytest.mark.parametrize("download", DOWNLOADS.values())
def test_a_finished_tasks_file_is_asked_for_again_for_a_few_minutes(monkeypatch, clock, download):
    refused_first(monkeypatch, 2, b"the video")
    assert download(URL) == b"the video"
    assert clock.slept == [10, 20]

    clock.now = 0.0
    refused_first(monkeypatch, 1000, b"")
    with pytest.raises(ProviderError, match="couldn't be downloaded"):
        download(URL)
    assert clock.now == LONGEST_WAIT


@pytest.mark.parametrize("problem", [PASSING["timed out"], lambda: http_error(429)], ids=["no answer", "rate limit"])
@pytest.mark.parametrize("download", DOWNLOADS.values())
def test_a_file_whose_first_try_takes_longer_than_the_wait_to_fail_is_still_asked_for_again(monkeypatch, clock,
                                                                                           download, problem):
    tries = []

    def slow_then_answered(request, timeout):
        tries.append(clock.now)
        if len(tries) == 1:
            # A file that trickles in, then breaks off: the timeout is for each read, not for the whole.
            clock.now += LONGEST_WAIT + 60
            raise problem()
        return Answer(b"the video")

    monkeypatch.setattr(urllib.request, "urlopen", slow_then_answered)
    assert download(URL) == b"the video"
    assert tries == [0, LONGEST_WAIT + 70]


# An answer that isn't JSON (a proxy's page, or one cut off with nothing to say so) passes too, where JSON is read.
UNREADABLE = {
    "a page": lambda: Answer(b"<html>Bad gateway</html>"),
    "not text": lambda: Answer(b'{"id": "\xff'),
}


@pytest.mark.parametrize("problem", PASSING | UNREADABLE)
@pytest.mark.parametrize("provider", STATUSES)
def test_a_status_that_meets_a_failure_that_passes_is_asked_for_again(meeting, clock, provider, problem):
    wait_for, done = STATUSES[provider]
    requests = meeting((PASSING | UNREADABLE)[problem], 2, json.dumps(done).encode())

    assert wait_for()["status"] in ("succeeded", "COMPLETED", "completed")

    assert [method for method, _, _ in requests] == ["GET"] * 3
    assert clock.slept[-2:] == [10, 20]


@pytest.mark.parametrize("problem", PASSING)
@pytest.mark.parametrize("provider", DOWNLOADS)
def test_a_file_that_meets_a_failure_that_passes_is_asked_for_again(meeting, clock, provider, problem):
    requests = meeting(PASSING[problem], 2, b"the video")
    assert DOWNLOADS[provider](URL) == b"the video"
    assert [url for _, url, _ in requests] == [URL] * 3
    assert clock.slept == [10, 20]


@pytest.mark.parametrize("provider", STATUSES)
def test_a_status_that_always_fails_is_given_up_on_5_minutes_after_its_first_failure(meeting, clock, provider):
    wait_for, _ = STATUSES[provider]
    requests = meeting(PASSING["HTTP 503"])

    with pytest.raises(ProviderError) as raised:
        wait_for()

    assert (raised.value.kind, raised.value.rate_limit) == ("busy", None)
    first = requests[0][2]
    assert [when - first for method, _, when in requests if method == "GET"] == [0, 10, 30, 70, 150, 300]


@pytest.mark.parametrize(("ask", "looks", "seconds"), [
    *((STATUSES[provider][0], 4, 540) for provider in ("kling", "modelark", "openrouter", "sync")),
    # Each look, and the cancel, takes a minute at most.
    (STATUSES["openai"][0], 5, 480),
    *((functools.partial(download, URL), 4, 540) for download in DOWNLOADS.values()),
], ids=[*STATUSES, *(f"{provider}'s file" for provider in DOWNLOADS)])
def test_a_provider_that_never_answers_is_given_up_on_before_a_stopping_worker_is_killed(monkeypatch, clock, ask,
                                                                                       looks, seconds):
    started = []

    def hang(request, timeout):
        started.append((request.get_method(), clock.now))
        clock.now += timeout
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(urllib.request, "urlopen", hang)
    with pytest.raises(ProviderError, match="didn't answer in time"):
        ask()

    assert [method for method, _ in started].count("GET") == looks
    assert clock.now - started[0][1] == seconds
    # The 10 minutes of stop_grace_period in compose.yaml.
    assert seconds < 600


def untrusted() -> urllib.error.URLError:
    return urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))


FINAL = {
    **{f"HTTP {status}": lambda status=status: http_error(status) for status in (400, 401, 403, 404, 409, 410)},
    "untrusted certificate": untrusted,
    "not an address": lambda: http.client.InvalidURL(f"URL can't contain control characters. {URL!r}"),
}


@pytest.mark.parametrize("problem", FINAL)
@pytest.mark.parametrize("ask", [
    *(wait_for for wait_for, _ in STATUSES.values()),
    *(functools.partial(download, URL) for download in DOWNLOADS.values()),
], ids=[*STATUSES, *(f"{provider}'s file" for provider in DOWNLOADS)])
def test_a_final_answer_is_asked_for_once(meeting, clock, request, ask, problem):
    if "openrouter's file" in request.node.callspec.id and problem == "HTTP 409":
        pytest.skip("OpenRouter's says the file isn't ready yet (test_openrouter_video_client.py)")
    requests = meeting(FINAL[problem])
    with pytest.raises(ProviderError) as raised:
        ask()
    assert [method for method, _, _ in requests].count("GET") == 1
    # At most the wait before the first look.
    assert len(clock.slept) <= 1
    assert raised.value.rate_limit is None
    # Neither the person nor the log is given the signed link.
    assert "secret" not in str(raised.value) and "secret" not in raised.value.message


def test_a_task_its_provider_says_failed_is_asked_about_once(meeting, clock):
    requests = meeting(PASSING["HTTP 503"], 0, json.dumps({"id": "task-1", "status": "failed"}).encode())
    assert modelark_api.wait_for("key", "task-1")["status"] == "failed"
    assert (len(requests), clock.slept) == (1, [])


def test_klings_servers_failing_inside_a_200_answer_pass_too(meeting, clock):
    wait_for, done = STATUSES["kling"]
    failing = json.dumps({"code": 5001, "message": PROVIDERS_WORDS}).encode()
    meeting(lambda: Answer(failing), 2, json.dumps(done).encode())
    assert wait_for()["status"] == "succeeded"
    assert clock.slept == [kling_api.POLL_SECONDS, 10, 20]


def test_openai_can_say_that_a_failure_wont_pass(monkeypatch, clock):
    asked = []

    def refuse(request, timeout):
        asked.append(request.get_method())
        error = http_error(503)
        error.headers["x-should-retry"] = "false"
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(ProviderError):
        STATUSES["openai"][0]()
    # Its cancel is the POST.
    assert asked == ["GET", "POST"]


def test_each_wait_is_logged_without_the_providers_words_or_the_link(meeting, clock, caplog):
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    meeting(PASSING["HTTP 503"], 1, b"the video")
    kling_api.download(URL)
    meeting(PASSING["HTTP 503"], 1, json.dumps(STATUSES["sync"][1]).encode())
    STATUSES["sync"][0]()
    meeting(lambda: Answer(json.dumps({"code": 5001, "message": PROVIDERS_WORDS}).encode()), 1,
            json.dumps(STATUSES["kling"][1]).encode())
    STATUSES["kling"][0]()

    assert [(record.getMessage(), record.levelno, record.fields) for record in caplog.records] == [
        ("asking again about a task", logging.WARNING, {"provider": provider, "seconds": 10, "problem": problem})
        for provider, problem in (
            ("Kling", "answered HTTP 503"), ("sync.so", "answered HTTP 503"), ("Kling", "answered with an error"),
        )
    ]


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
