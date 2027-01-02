"""How failures are told to the person making the film and to the log: providers' errors sorted by kind, and what a
failed step, job or request says (see server/clients/errors.py and server/production/failures.py)."""

import http.client
import io
import json
import logging
import ssl
import urllib.error
import urllib.request
from email.message import Message

import pytest
from conftest import Answer, CutOffAnswer, http_error, met
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from test_suggestions import DRAFT, kit_defaults  # noqa: F401 (a fixture)

from server.api.app import _problems
from server.clients.base_client import MissingApiKeyError, NotInstalledError, PlatformNotRunError
from server.clients.byteplus_client import modelark_api
from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.errors import ProviderError, RateLimit, http_kind, http_passes, not_reached, passes
from server.clients.google_client import gemini_api
from server.clients.kling_client import kling_api
from server.clients.local_client import ollama_text
from server.clients.openai_client import openai_api
from server.clients.openrouter_client import openrouter_api
from server.clients.sync_client import sync_api
from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER, JsonFormatter, TextFormatter
from server.production import failures
from server.production.failures import Failure, KeyCheckResult, failure_of, key_check
from server.production.pipeline import StepFailedError
from server.production.steps.base_step import StepError

REF = "ab12cd"
JSON = {"Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def fixed_reference(monkeypatch):
    monkeypatch.setattr(failures, "new_reference", lambda: REF)


@pytest.fixture
def logged(caplog):
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    return caplog


def records(caplog, message):
    return [record for record in caplog.records if record.getMessage() == message]


def problems(refused) -> list[tuple[str, list]]:
    """A refused request's problems, as (type, loc), once each is seen to have those and its msg and nothing more:
    not what was sent."""
    detail = refused.json()["detail"]
    for each in detail:
        assert set(each) == {"type", "loc", "msg"} and each["msg"], each
    return [(each["type"], each["loc"]) for each in detail]


def json_body(body) -> io.BytesIO:
    return io.BytesIO(json.dumps(body).encode())


def answering(monkeypatch, status: int, body):
    """urlopen answering every request with an HTTP error of status, with a JSON body."""

    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, status, "Refused", Message(), json_body(body))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def unreachable(monkeypatch, error: OSError | None = None):
    """urlopen failing every request: it can't connect (a URLError), or with error, the connection times out or drops
    while waiting for the answer, which urllib raises as it is."""

    def fail(request, timeout):
        raise error or urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", fail)


def raised(call) -> ProviderError:
    with pytest.raises(ProviderError) as caught:
        call()
    return caught.value


# Sorting providers' errors


@pytest.mark.parametrize(("status", "kind"), [
    (400, "invalid"), (401, "setup"), (402, "setup"), (403, "setup"), (404, "invalid"), (422, "invalid"),
    (429, "busy"), (500, "busy"), (503, "busy"), (529, "busy"),
])
def test_an_http_status_alone_says_what_kind_of_problem_it_is(status, kind):
    assert http_kind(status) == kind


@pytest.mark.parametrize(("code", "kind"), [
    (1002, "setup"), (1102, "setup"), (1201, "invalid"), (1301, "refused"), (1302, "busy"), (1304, "setup"),
    (5001, "busy"), (9999, "invalid"),
])
def test_klings_codes_say_more_than_its_http_status(monkeypatch, code, kind):
    answering(monkeypatch, 400, {"code": code, "message": "Something"})
    assert raised(lambda: kling_api.get("key", "/v1/anything")).kind == kind


def test_a_kling_refusal_inside_a_200_answer_goes_by_its_code(monkeypatch):
    refused = json_body({"code": 1301, "message": "Content security policy triggered", "data": None})
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: refused)

    error = raised(lambda: kling_api.get("key", "/v1/anything"))
    assert (error.kind, error.reason) == ("refused", "Content security policy triggered")
    assert error.message == (
        "Kling refused to make this: Content security policy triggered. Change what it's asked for and try again."
    )


def test_a_kling_rate_limit_inside_a_200_answer_is_one_too(monkeypatch):
    refused = json_body({"code": 1303, "message": "Too many tasks", "data": None})
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: refused)

    error = raised(lambda: kling_api.create_task("key", "/omni-video/kling-4.0", {}))
    assert (error.kind, error.rate_limit) == ("busy", RateLimit(None, nothing_made=True))


@pytest.mark.parametrize(("status", "detail", "kind"), [
    (401, {"status": "quota_exceeded", "message": "This request exceeds your quota"}, "setup"),
    (429, {"status": "too_many_concurrent_requests", "message": "Too many"}, "busy"),
    (400, {"status": "bad_prompt", "message": "The prompt names an artist"}, "refused"),
    (400, {"status": "voice_not_found", "message": "No such voice"}, "invalid"),
])
def test_elevenlabs_statuses_say_more_than_its_http_status(monkeypatch, status, detail, kind):
    answering(monkeypatch, status, {"detail": detail})
    assert raised(lambda: elevenlabs_api.subscription("key")).kind == kind


@pytest.mark.parametrize(("status", "code", "kind"), [
    (400, "moderation_blocked", "refused"),
    (429, "insufficient_quota", "setup"),
    (429, "rate_limit_exceeded", "busy"),
    (429, "billing_not_active", "setup"),
    (429, "project_spend_limit_exceeded", "setup"),
    (400, None, "invalid"),
])
def test_openais_codes_say_more_than_its_http_status(monkeypatch, status, code, kind):
    answering(monkeypatch, status, {"error": {"message": "Refused", "code": code}})
    error = raised(lambda: openai_api.post("/images/generations", {"model": "m"}, "key"))
    assert error.kind == kind
    # A 429 about the account isn't waited for.
    assert (error.rate_limit is not None) == (status == 429 and kind == "busy")


def test_openai_can_say_that_waiting_wont_help(monkeypatch):
    headers = Message()
    headers["x-should-retry"] = "false"

    def refuse(request, timeout):
        body = json_body({"error": {"message": "Too large", "code": "rate_limit_exceeded"}})
        raise urllib.error.HTTPError(request.full_url, 429, "Refused", headers, body)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    error = raised(openai_images)
    assert (error.kind, error.rate_limit) == ("busy", None)


def quota(name: str) -> dict:
    return {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": name}]}


def retry_info(delay: str) -> dict:
    return {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}


PER_MINUTE, PER_DAY = "GenerateRequestsPerMinutePerProjectPerModel", "GenerateRequestsPerDayPerProjectPerModel"


@pytest.mark.parametrize(("details", "limit"), [
    ([quota(PER_MINUTE), retry_info("34.07s")], RateLimit(34.07, nothing_made=True)),
    ([quota(PER_MINUTE)], RateLimit(None, nothing_made=True)),
    ([retry_info("3s")], RateLimit(3, nothing_made=True)),
    # A used-up day, whatever wait it gives, and a refusal that doesn't say what was used up.
    ([quota(PER_DAY), retry_info("3s")], None),
    ([quota(PER_MINUTE), quota(PER_DAY), retry_info("3s")], None),
    ([retry_info("soon")], None),
    ([quota("Something")], None),
    (["not an object", {"violations": "none"}], None),
    (None, None),
])
def test_a_gemini_quota_is_waited_for_only_when_its_details_say_that_helps(monkeypatch, details, limit):
    answering(monkeypatch, 429, {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED",
                                           "details": details}})
    error = raised(lambda: gemini_api.create_interaction({"model": "m"}, "key"))
    assert (error.kind, error.rate_limit) == ("busy", limit)


@pytest.mark.parametrize(("status", "said", "kind"), [
    (429, "RESOURCE_EXHAUSTED", "busy"), (403, "PERMISSION_DENIED", "setup"), (400, "INVALID_ARGUMENT", "invalid"),
])
def test_geminis_statuses_say_more_than_its_http_status(monkeypatch, status, said, kind):
    answering(monkeypatch, status, {"error": {"message": "Refused", "status": said}})
    assert raised(lambda: gemini_api.create_interaction({"model": "m"}, "key")).kind == kind


def test_a_gemini_key_that_isnt_valid_is_a_setup_problem(monkeypatch):
    # Google answers a key that isn't valid with 400 INVALID_ARGUMENT, like a request that isn't; its reason says which.
    reason = {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}
    answering(monkeypatch, 400, {"error": {"message": "API key not valid", "status": "INVALID_ARGUMENT",
                                           "details": [reason]}})
    assert raised(lambda: gemini_api.create_interaction({"model": "m"}, "key")).kind == "setup"


def test_sync_goes_by_its_http_status(monkeypatch):
    answering(monkeypatch, 402, {"message": "Out of credits"})
    assert raised(lambda: sync_api.create_generation("key", {}, {})).kind == "setup"


def test_ollama_without_the_model_or_not_answering_is_mythras_setup(monkeypatch):
    answering(monkeypatch, 404, {"error": "model 'qwen' not found"})
    missing = raised(lambda: ollama_text.chat("qwen", "Hi", None, think=False))
    assert missing.kind == "setup" and "ollama pull qwen" in missing.message
    unreachable(monkeypatch)
    assert raised(lambda: ollama_text.chat("qwen", "Hi", None, think=False)).kind == "setup"


def openai_images():
    return openai_api.post("/images/generations", {"model": "m"}, "key")


@pytest.mark.parametrize(("call", "status", "body", "out_of_credit"), [
    (lambda: kling_api.get("key", "/v1/anything"), 429, {"code": 1102, "message": "Account balance not enough"}, True),
    (lambda: kling_api.get("key", "/v1/anything"), 429, {"code": 1101, "message": "Account in arrears"}, True),
    (lambda: kling_api.get("key", "/v1/anything"), 401, {"code": 1002, "message": "Wrong key"}, False),
    (lambda: elevenlabs_api.subscription("key"), 401, {"detail": {"status": "quota_exceeded", "message": "X"}}, True),
    (lambda: elevenlabs_api.subscription("key"), 401, {"detail": {"status": "invalid_api_key"}}, False),
    (openai_images, 429, {"error": {"message": "X", "code": "insufficient_quota"}}, True),
    (openai_images, 429, {"error": {"message": "X", "code": None, "type": "insufficient_quota"}}, True),
    (openai_images, 429, {"error": {"message": "X", "code": "credit_balance_exhausted"}}, True),
    (openai_images, 429, {"error": {"message": "X", "code": "billing_not_active"}}, False),
    (openai_images, 401, {"error": {"message": "X", "code": "invalid_api_key"}}, False),
    (lambda: modelark_api.create_task("key", {}), 403, {"error": {"code": "AccountOverdueError"}}, True),
    (lambda: modelark_api.create_task("key", {}), 429, {"error": {"code": "QuotaExceeded.Trial"}}, True),
    (lambda: modelark_api.create_task("key", {}), 404, {"error": {"code": "ModelNotOpen"}}, False),
    (lambda: gemini_api.create_interaction({"model": "m"}, "key"), 402, {"error": {"message": "Pay"}}, True),
    (lambda: openrouter_api.create_video("key", {}), 402, {"error": {"message": "Add credits"}}, True),
    (lambda: openrouter_api.create_video("key", {}), 401, {"error": {"message": "Wrong key"}}, False),
    (lambda: sync_api.create_generation("key", {}, {}), 402, {"message": "Out of credits"}, True),
    (lambda: sync_api.create_generation("key", {}, {}), 401, {"message": "Wrong key"}, False),
])
def test_a_provider_saying_the_account_is_out_of_credit_is_told_so(monkeypatch, call, status, body, out_of_credit):
    answering(monkeypatch, status, body)
    error = raised(call)
    assert (error.kind, error.out_of_credit) == ("setup", out_of_credit)
    assert error.message.endswith("is out of credit.") == out_of_credit


def kling_voices():
    return kling_api.get("key", "/v1/anything")


def elevenlabs_plan():
    return elevenlabs_api.subscription("key")


def modelark_task():
    return modelark_api.create_task("key", {})


def openrouter_video():
    return openrouter_api.create_video("key", {})


def gemini_video():
    return gemini_api.create_interaction({"model": "m"}, "key")


def sync_job():
    return sync_api.create_generation("key", {}, {})


def google_error(status: str, *reasons: str) -> dict:
    """A Google API's error answer, with a detail for each reason."""
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason} for reason in reasons]
    return {"error": {"message": "Refused", "status": status, "details": details}}


@pytest.mark.parametrize(("call", "status", "body"), [
    (kling_voices, 401, {"code": 1000, "message": "Authentication failed"}),
    (kling_voices, 401, {"code": 1002, "message": "Wrong key"}),
    (kling_voices, 401, {"code": 1004, "message": "Expired"}),
    (openai_images, 401, {"error": {"message": "X", "code": "invalid_api_key"}}),
    (elevenlabs_plan, 401, {"detail": {"status": "invalid_api_key", "message": "X"}}),
    (elevenlabs_plan, 401, {"detail": {"code": "invalid_api_key", "message": "X"}}),
    (modelark_task, 401, {"error": {"code": "AuthenticationError", "message": "X"}}),
    (gemini_video, 400, google_error("INVALID_ARGUMENT", "API_KEY_INVALID")),
    (gemini_video, 401, google_error("UNAUTHENTICATED")),
    (openrouter_video, 401, {"error": {"code": 401, "message": "User not found."}}),
    (sync_job, 401, {"message": "Wrong key"}),
])
def test_a_provider_refusing_the_key_itself_says_to_check_it(monkeypatch, call, status, body):
    answering(monkeypatch, status, body)
    error = raised(call)
    assert (error.kind, error.api_key) == ("setup", "refused")
    failure = failure_of(error)
    assert (failure.ref, failure.expected) == (None, True)
    assert failure.message.endswith("Check it in Settings.")


@pytest.mark.parametrize(("call", "status", "body"), [
    # What the key may do, the account, or where it's used from; or an answer that doesn't say which it is.
    (kling_voices, 403, {"code": 1103, "message": "No access"}),
    (kling_voices, 429, {"code": 1100, "message": "Account exception"}),
    (kling_voices, 403, {"code": 1304, "message": "IP not allowed"}),
    (kling_voices, 401, {"message": "Unauthorized"}),
    (openai_images, 401, {"error": {"message": "X", "code": "ip_not_authorized"}}),
    (openai_images, 401, {"error": {"message": "X", "code": None}}),
    (openai_images, 403, {"error": {"message": "X", "code": None}}),
    (elevenlabs_plan, 401, {"detail": {"status": "missing_permissions", "message": "X"}}),
    (elevenlabs_plan, 401, {"detail": {"status": "quota_exceeded", "message": "X"}}),
    (elevenlabs_plan, 401, {"detail": {"status": "detected_unusual_activity", "message": "X"}}),
    (elevenlabs_plan, 401, {"detail": {"message": "X"}}),
    (modelark_task, 401, {"error": {"code": "InvalidAccountStatus", "message": "X"}}),
    (modelark_task, 401, {}),
    (modelark_task, 403, {"error": {"code": "AccessDenied", "message": "X"}}),
    (modelark_task, 404, {"error": {"code": "ModelNotOpen", "message": "X"}}),
    (gemini_video, 403, google_error("PERMISSION_DENIED")),
    (gemini_video, 403, google_error("PERMISSION_DENIED", "API_KEY_SERVICE_BLOCKED")),
    (gemini_video, 401, google_error("UNAUTHENTICATED", "API_KEY_SERVICE_BLOCKED")),
    (gemini_video, 401, google_error("UNAUTHENTICATED", "ACCESS_TOKEN_TYPE_UNSUPPORTED")),
    (openrouter_video, 401, {"error": {"message": "X", "metadata": {"provider_name": "Alibaba"}}}),
    (openrouter_video, 403, {"error": {"message": "X"}}),
    (sync_job, 402, {"message": "Out of credits"}),
    (sync_job, 403, {"message": "Forbidden"}),
])
def test_a_refusal_about_anything_but_the_key_itself_needs_attention(monkeypatch, call, status, body):
    answering(monkeypatch, status, body)
    error = raised(call)
    assert (error.kind, error.api_key) == ("setup", None)
    assert failure_of(error).ref == REF


PROVIDER_CALLS = [kling_voices, elevenlabs_plan, openai_images, gemini_video, sync_job, modelark_task,
                  openrouter_video]


@pytest.mark.parametrize("call", PROVIDER_CALLS)
def test_a_provider_that_cant_be_reached_is_busy(monkeypatch, call):
    unreachable(monkeypatch)
    error = raised(call)
    assert error.kind == "busy" and "isn't reachable: Name or service not known" in str(error)


@pytest.mark.parametrize("call", PROVIDER_CALLS)
@pytest.mark.parametrize(("problem", "said"), [
    (TimeoutError("The read operation timed out"), "didn't answer in time"),
    (ConnectionResetError("Connection reset by peer"), "isn't reachable: Connection reset by peer"),
])
def test_a_provider_that_stops_answering_is_busy_not_mythras_fault(monkeypatch, call, problem, said):
    # Once connected, urllib raises these as they are, not as a URLError.
    unreachable(monkeypatch, problem)
    error = raised(call)
    assert error.kind == "busy" and said in str(error)
    assert failure_of(error).expected


@pytest.mark.parametrize("call", [
    *PROVIDER_CALLS, lambda: kling_api.create_task("key", "/omni-video/kling-4.0", {}),
])
@pytest.mark.parametrize(("problem", "said"), [
    (CutOffAnswer, "stopped partway through its answer: IncompleteRead(7 bytes read, 100 more expected)"),
    (lambda: Answer(b"<html>Bad gateway</html>"), "gave an answer that can't be read: Expecting value"),
    (lambda: Answer(b'{"id": "\xff'), "gave an answer that can't be read: 'utf-8' codec can't decode"),
    (lambda: http.client.BadStatusLine("<html>Bad gateway"), "gave an answer that can't be read: BadStatusLine"),
    (lambda: http_error(503, CutOffAnswer()), "(HTTP 503)"),
])
def test_an_answer_that_cant_be_read_whole_is_busy_not_mythras_fault(monkeypatch, call, problem, said):
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: met(problem))
    error = raised(call)
    assert error.kind == "busy" and said in str(error) and "html" not in str(error)
    assert failure_of(error).expected


@pytest.mark.parametrize("call", [
    lambda: elevenlabs_api.text_to_speech("key", "voice", {}),
    lambda: elevenlabs_api.compose_music("key", {}),
    lambda: elevenlabs_api.sound_effect("key", {}),
], ids=["speech", "music", "sound"])
@pytest.mark.parametrize(("problem", "said"), [
    (CutOffAnswer, "ElevenLabs stopped partway through its answer"),
    (lambda: http_error(503, CutOffAnswer()), "(HTTP 503)"),
], ids=["audio", "refusal"])
def test_elevenlabs_audio_that_is_cut_off_is_busy_and_never_started_over(monkeypatch, call, problem, said):
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: met(problem))
    error = raised(call)
    assert (error.kind, error.rate_limit) == ("busy", None) and said in str(error)
    assert failure_of(error).expected


@pytest.mark.parametrize(("call", "nothing_made"), [
    (lambda: elevenlabs_api.text_to_speech("key", "voice", {}), True),
    (lambda: elevenlabs_api.voices("key"), False),
], ids=["speech", "voices"])
def test_a_rate_limit_whose_answer_is_cut_off_is_still_one(monkeypatch, call, nothing_made):
    # The status alone says that nothing was made, so waiting it out can't pay for anything twice.
    def limited():
        return http_error(429, CutOffAnswer())

    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: met(limited))
    error = raised(call)
    assert (error.kind, error.rate_limit) == ("busy", RateLimit(None, nothing_made=nothing_made))


@pytest.mark.parametrize(("call", "before"), [
    (lambda: gemini_api.list_models("key"), []),
    (lambda: elevenlabs_api.voices("key"), []),
    (lambda: elevenlabs_api.voices("key"), [{"voices": [], "has_more": True, "next_page_token": "page2"}]),
], ids=["gemini's models", "elevenlabs' voices", "their second page"])
def test_a_list_that_is_cut_off_is_busy(monkeypatch, call, before):
    answers = [*(Answer(json.dumps(page).encode()) for page in before), CutOffAnswer()]
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: answers.pop(0))
    error = raised(call)
    assert error.kind == "busy" and "stopped partway through its answer" in str(error)
    assert not answers


def test_which_failures_pass():
    assert [status for status in (400, 401, 402, 403, 404, 408, 409, 410, 422, 429, 500, 503, 524, 529)
            if http_passes(status)] == [408, 500, 503, 524, 529]
    untrusted = ssl.SSLCertVerificationError(1, "certificate verify failed")
    assert passes(http_error(503)) and passes(TimeoutError()) and passes(http.client.IncompleteRead(b""))
    assert passes(urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")))
    assert not passes(http_error(404))
    assert not passes(untrusted) and not passes(urllib.error.URLError(untrusted))
    assert not passes(http.client.InvalidURL("nonnumeric port"))


def test_only_a_busy_provider_can_be_failing_for_the_moment():
    assert ProviderError("busy", "HTTP 503", passing=True).passing
    assert not ProviderError("busy", "HTTP 409").passing
    for kind in ("refused", "setup", "invalid", "failed"):
        assert not ProviderError(kind, "HTTP 503", passing=True).passing


def test_a_call_that_got_no_answer_is_told_without_the_address_asked():
    # A finished task's file has a signed link, which http.client and a redirect's refusal repeat.
    link = "https://files.example/a b.mp4?sig=secret"
    assert not_reached(http.client.InvalidURL(f"URL can't contain control characters. {link!r}")) == (
        "can't be asked: the address isn't a valid one"
    )
    redirect = f"Found - Redirection to url '{link}' is not allowed"
    assert not_reached(urllib.error.HTTPError(link, 302, redirect, Message(), None)) == "answered HTTP 302"


# What the person is told


def test_the_person_is_told_what_they_can_act_on_and_the_log_what_the_provider_said():
    refused = ProviderError("refused", "HTTP 400: blocked (code 7)", "The prompt names a real person.")
    assert str(refused) == "HTTP 400: blocked (code 7)"
    assert refused.message == (
        "The model's provider refused to make this: The prompt names a real person. Change what it's asked for and "
        "try again."
    )
    # Only a refusal's or a failure's reason is the person's to read.
    assert ProviderError("busy", "HTTP 503", "Upstream connect error").message == (
        "The model's provider is busy or can't be reached right now. Try again in a few minutes."
    )
    assert ProviderError("failed", "task-1 failed", None).message == (
        "The model's provider couldn't make it this time. Try again."
    )
    assert MissingApiKeyError("Kling", "kling has no API key set", "missing").message == (
        "Kling's API key isn't set. Add it in Settings to use its models."
    )
    assert MissingApiKeyError("Kling", "encrypted with another secret key file", "unreadable").message == (
        "Kling's API key can't be read: Mythra's secret key file changed since it was saved. Enter it again in "
        "Settings."
    )


def test_a_missing_key_needs_no_reference_to_the_log():
    failure = failure_of(MissingApiKeyError("Kling", "kling has no API key set", "missing"))

    assert (failure.ref, failure.expected) == (None, True)
    assert failure.message == "Kling's API key isn't set. Add it in Settings to use its models."
    assert ProviderError("refused", "nope", api_key="missing").api_key is None


def test_a_refused_key_says_to_check_it_with_no_reference_to_the_log():
    error = ProviderError("setup", "HTTP 401: wrong key", provider="Kling", api_key="refused")

    assert failure_of(error) == Failure(
        "Kling refused Mythra's API key: it may have been revoked or have expired. Check it in Settings.",
        "HTTP 401: wrong key", None, True,
    )
    assert ProviderError("busy", "HTTP 503", api_key="refused").api_key is None


def test_an_account_out_of_credit_is_told_so_rather_than_that_its_key_is_refused():
    error = ProviderError("setup", "HTTP 401", provider="Kling", out_of_credit=True, api_key="refused")

    assert error.api_key is None
    assert error.message == "Kling can't be used right now: Mythra's account with it is out of credit."
    assert failure_of(error).ref == REF


def test_advice_on_a_setup_problem_is_told_with_no_reference_to_the_log():
    error = ProviderError("setup", "Connection refused", provider="The local text model", advice="it's off. Start it.")

    assert error.message == "The local text model can't be used right now: it's off. Start it."
    assert failure_of(error) == Failure(error.message, "Connection refused", None, True)
    assert ProviderError("failed", "no picture", advice="Start it.").advice is None


def test_advice_on_a_busy_problem_is_told_unless_the_provider_says_how_long_to_wait():
    error = ProviderError("busy", "timed out", provider="The local text model", advice="it's slow. Choose another.")

    assert error.message == "The local text model can't be used right now: it's slow. Choose another."
    assert failure_of(error) == Failure(error.message, "timed out", None, True)
    waiting = ProviderError("busy", "HTTP 429", provider="Kling", advice="Wait.", rate_limit=RateLimit(3600))
    assert waiting.message == (
        "Kling takes no more requests from Mythra's account for now. Try again in about 60 minutes."
    )


def test_a_model_this_server_doesnt_run_says_why_with_no_reference_to_the_log():
    for error in (NotInstalledError("Not installed on this server"), PlatformNotRunError("Not in this demo")):
        failure = failure_of(error)
        assert (failure.message, failure.ref, failure.expected) == (str(error), None, True)


def test_what_a_key_check_says():
    assert key_check("Kling", None) == KeyCheckResult(True, "Kling took the key.")
    poor = ProviderError("setup", "HTTP 402", out_of_credit=True)
    assert key_check("Kling", poor).works is True
    for refused in (ProviderError("setup", "HTTP 401"), ProviderError("setup", "HTTP 401", api_key="refused")):
        assert key_check("Kling", refused) == KeyCheckResult(
            False, "Kling refused the key. Check that it was copied whole and is still active."
        )
    assert key_check("Kling", ProviderError("busy", "HTTP 503")).works is None
    odd = key_check("Kling", ProviderError("invalid", "HTTP 400"))
    assert (odd.works, odd.ref is not None) == (None, True)
    assert odd.message.startswith("Kling's answer didn't say whether the key works (ref ")


def test_only_a_setup_problem_is_out_of_credit():
    assert ProviderError("setup", "HTTP 402", provider="Kling", out_of_credit=True).message == (
        "Kling can't be used right now: Mythra's account with it is out of credit."
    )
    assert not ProviderError("busy", "HTTP 429", out_of_credit=True).out_of_credit


def test_what_whoever_runs_mythra_has_to_look_into_gets_a_reference_to_the_log():
    busy = failure_of(ProviderError("busy", "HTTP 429"))
    assert (busy.ref, busy.expected, busy.detail) == (None, True, "HTTP 429")

    setup = failure_of(ProviderError("setup", "HTTP 401"))
    assert setup.message.endswith(f"needs attention. (ref {REF})")
    assert (setup.ref, setup.expected, setup.detail) == (REF, False, "HTTP 401")
    assert failure_of(ProviderError("invalid", "HTTP 400: bad field")).ref == REF


def test_a_problem_with_the_project_is_told_as_it_is_and_a_bug_isnt():
    assert failure_of(StepError("Set a voice for Elias")).message == "Set a voice for Elias"
    # A ValueError says what's wrong for the person, but may be a bug, so it's looked into.
    too_many = failure_of(ValueError("Kling takes at most 3 voices in a clip"))
    assert (too_many.message, too_many.expected) == (f"Kling takes at most 3 voices in a clip (ref {REF})", False)

    bug = failure_of(KeyError("shot_09"))
    assert bug.message == f"Something went wrong in Mythra. It's been logged. (ref {REF})"
    assert (bug.detail, bug.expected) == ("KeyError: 'shot_09'", False)


def test_a_failed_step_tells_the_slot_and_logs_the_providers_words(pipeline, project_id, kit, logged):
    def out_of_credits(request):
        raise ProviderError("setup", "HTTP 402: credits exhausted (code 1102)")

    kit.handlers[ModelType.SPEECH] = out_of_credits
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "voice")

    slot = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    assert slot.error == (
        f"The model's provider can't be used right now: Mythra's account or setup with it needs attention. (ref {REF})"
    )
    [failed] = records(logged, "step failed")
    assert failed.levelno == logging.ERROR and not failed.exc_info
    assert (failed.fields["error"], failed.fields["ref"]) == ("HTTP 402: credits exhausted (code 1102)", REF)


REFUSED_KEY = (
    "The model's provider refused Mythra's API key: it may have been revoked or have expired. Check it in Settings."
)


def test_a_step_whose_key_is_refused_says_to_check_it_and_logs_a_warning(pipeline, project_id, kit, logged):
    def refuse(request):
        raise ProviderError("setup", "HTTP 401: Wrong key (code 1002)", api_key="refused")

    kit.handlers[ModelType.SPEECH] = refuse
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "voice")

    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").error == REFUSED_KEY
    [failed] = records(logged, "step failed")
    assert failed.levelno == logging.WARNING and not failed.exc_info
    assert failed.fields["error"] == "HTTP 401: Wrong key (code 1002)"
    assert "ref" not in failed.fields


OLLAMA_GONE = (
    "The local text model can't be used right now: it runs on Ollama, which isn't answering at MYTHRA_OLLAMA_URL. "
    "Start Ollama (with compose.gpu.yaml: docker compose up -d ollama), or correct the address if it's elsewhere, and "
    "try again."
)


def test_a_script_step_that_finds_ollama_gone_says_to_start_it(pipeline, project_id, monkeypatch, logged):
    pipeline.set_model(project_id, "script", "local", "qwen3.5-9b")
    scene = pipeline.new_scene(project_id)
    unreachable(monkeypatch)
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "script")

    assert pipeline.slot(project_id, scene, "script").error == OLLAMA_GONE
    [failed] = records(logged, "step failed")
    assert failed.levelno == logging.WARNING and not failed.exc_info
    assert failed.fields["error"].endswith("isn't reachable: Name or service not known")
    assert "ref" not in failed.fields


# What every user name and password in these addresses is made of.
MARK = "zq7hunter"
NOT_ASKED = (
    "Ollama can't be asked: the address in MYTHRA_OLLAMA_URL {}. It has to be http:// or https://, then a host's name "
    "or IP address (an IPv6 one in square brackets), then maybe a :port and a /path of letters, digits, '.', '_', '~' "
    "and '-', and nothing else (see docs/local-models.md). It isn't shown here, since it may hold a password"
)
HAS_AT = NOT_ASKED.format("has an @ in it, as one with a user name or password does, and Mythra sends neither")
NOT_PLAIN = NOT_ASKED.format("doesn't have just a host, a port in digits (65535 at most) and a path after the //")
# An address with a password, in forms that read as something else: a "/" in the password, an @ before that, quotes
# kept around it, and an @ written %40 or full-width.
WITH_A_PASSWORD = pytest.mark.parametrize(("address", "said"), [
    (f"http://{MARK}:{MARK}/{MARK}@gpu-box:11434", HAS_AT),
    (f"http://{MARK}:{MARK}@{MARK}?{MARK}@gpu-box:11434", HAS_AT),
    (f'"http://{MARK}:{MARK}@gpu-box:11434"', HAS_AT),
    (f"http://{MARK}:{MARK}%40gpu-box:11434", NOT_PLAIN),
    (f"http://{MARK}:{MARK}\uff20gpu-box:11434", NOT_PLAIN),
], ids=["slash-in-password", "at-then-question-mark", "in-quotes", "percent-40", "full-width-at"])


def use_ollama_address(monkeypatch, address: str) -> list[str]:
    """Ollama at the address, unreachable; returns where its requests were sent."""
    settings = ollama_text.get_settings().model_copy(update={"mythra_ollama_url": address})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: settings)
    asked = []

    def fail(request, timeout):
        asked.append(request if isinstance(request, str) else request.full_url)
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    return asked


def lines(caplog) -> str:
    """Everything logged, as the log has it in each of its formats."""
    return "\n".join(formatter.format(record) for record in caplog.records
                     for formatter in (TextFormatter(), JsonFormatter()))


@WITH_A_PASSWORD
def test_a_script_step_whose_ollama_address_has_a_password_logs_nothing_of_it(
    pipeline, project_id, monkeypatch, logged, address, said
):
    # Chosen while the address was a plain one: with this one the model is listed as not installed.
    pipeline.set_model(project_id, "script", "local", "qwen3.5-9b")
    scene = pipeline.new_scene(project_id)
    asked = use_ollama_address(monkeypatch, address)
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "script")

    assert asked == []
    assert MARK not in lines(logged)
    assert pipeline.slot(project_id, scene, "script").error == OLLAMA_GONE
    [failed] = records(logged, "step failed")
    assert failed.levelno == logging.WARNING and not failed.exc_info
    assert failed.fields["error"] == said and "ref" not in failed.fields
    [call] = records(logged, "model call failed")
    assert call.fields["error"] == f"OllamaError: {said}"


@WITH_A_PASSWORD
def test_a_suggestion_whose_ollama_address_has_a_password_logs_nothing_of_it(
    client, store, monkeypatch, logged, address, said
):
    store.set_default_model("local", "qwen3.5-9b")
    asked = use_ollama_address(monkeypatch, address)
    response = client.post("/suggestions", json={"field": "title", "draft": DRAFT})

    assert asked == []
    assert MARK not in lines(logged)
    assert (response.status_code, response.json()) == (502, {"detail": OLLAMA_GONE, "kind": "setup", "ref": None})
    [failed] = records(logged, "provider failed")
    assert (failed.levelno, failed.fields["error"]) == (logging.WARNING, said)


# The API


def test_a_provider_failing_a_request_is_a_502_saying_what_to_do(client, kit_defaults, logged):  # noqa: F811
    def refuse(prompt):
        raise ProviderError("refused", "HTTP 400: policy", "It names a real person")

    kit_defaults.handlers[ModelType.TEXT] = refuse
    response = client.post("/suggestions", json={"field": "description", "draft": DRAFT,
                                                     "entry": {"kind": "character", "index": 0}})

    assert response.status_code == 502
    assert response.json() == {
        "detail": "The model's provider refused to make this: It names a real person. Change what it's asked for and "
                  "try again.",
        "kind": "refused",
        "ref": None,
    }
    [failed] = records(logged, "provider failed")
    assert (failed.levelno, failed.fields["error"]) == (logging.WARNING, "HTTP 400: policy")


def test_a_suggestion_whose_key_is_refused_says_to_check_it(client, kit_defaults):  # noqa: F811
    def refuse(prompt):
        raise ProviderError("setup", "HTTP 401: Wrong key", api_key="refused")

    kit_defaults.handlers[ModelType.TEXT] = refuse
    response = client.post("/suggestions", json={"field": "title", "draft": DRAFT})

    assert response.status_code == 502
    assert response.json() == {"detail": REFUSED_KEY, "kind": "setup", "ref": None}


def test_a_suggestion_that_finds_ollama_gone_says_to_start_it(client, store, monkeypatch):
    store.set_default_model("local", "qwen3.5-9b")
    unreachable(monkeypatch)
    response = client.post("/suggestions", json={"field": "title", "draft": DRAFT})

    assert response.status_code == 502
    assert response.json() == {"detail": OLLAMA_GONE, "kind": "setup", "ref": None}


def test_a_refused_request_has_a_reference_to_its_log_line_and_says_when_the_page_is_out_of_date(
    client, project_id, logged
):
    unknown = client.patch(f"/projects/{project_id}", json={"titel": "Typo"})
    wrong = client.patch(f"/projects/{project_id}", json={"aspect_ratio": "wide"})

    assert unknown.status_code == wrong.status_code == 422
    assert (unknown.json()["ref"], unknown.json()["outdated"], wrong.json()["outdated"]) == (REF, True, False)
    # Where each problem is, for whoever calls the API by hand.
    assert unknown.json()["detail"][0]["loc"] == ["body", "titel"]
    assert "Typo" not in unknown.text
    refused = records(logged, "request refused")
    assert [record.fields["outdated"] for record in refused] == [True, False]
    # Where each problem is and what it is; not what was sent, which can be a password.
    assert "body.titel" in refused[0].fields["error"] and "Typo" not in refused[0].fields["error"]


def test_a_refused_request_whose_path_has_an_escape_character_writes_none_to_the_log(client, logged):
    assert client.get("/jobs/%1B%5B2J").status_code == 422
    [refused] = records(logged, "request refused")
    # The path is the request's, decoded; the text format writes the character as its escape, as the JSON format does.
    assert refused.fields["path"] == "/jobs/\x1b[2J"
    assert TextFormatter().format(refused).endswith(
        f'WARNING server.api.app: request refused path="/jobs/\\u001b[2J" error={json.dumps(refused.fields["error"])} '
        f"ref={REF} outdated=False"
    )
    assert "\x1b" not in lines(logged)
    assert json.loads(JsonFormatter().format(refused))["path"] == "/jobs/\x1b[2J"


def test_a_refused_request_says_where_and_whats_wrong_and_not_what_was_sent(client, project_id, logged):
    secret = "a password nobody should read back"
    # A value past its field's limit, in a body and in a path.
    long = client.post("/auth/login", json={"username": "a" * 65, "password": secret})
    assert (long.status_code, problems(long)) == (422, [("string_too_long", ["body", "username"])])
    # The limit is said in words.
    assert "64" in long.json()["detail"][0]["msg"]
    assert {key: value for key, value in long.json().items() if key != "detail"} == {
        "more": 0, "ref": REF, "outdated": False}
    no_scene = client.get(f"/projects/{project_id}/scenes/0")
    assert (no_scene.status_code, problems(no_scene)) == (422, [("greater_than_equal", ["path", "scene"])])
    # A field left out: FastAPI's own answer repeats everything sent beside it.
    missing = client.post("/auth/login", json={"password": secret})
    assert (missing.status_code, problems(missing)) == (422, [("missing", ["body", "username"])])
    assert missing.json()["outdated"] is True
    # A value as long as a request can be is answered as shortly as any.
    huge = client.post("/auth/login", json={"username": "a" * 1_000_000, "password": secret})
    assert (huge.status_code, huge.json()) == (422, long.json())
    # A file where a form's text goes, which isn't read to say so.
    picture = ("logo.png", b"not read", "image/png")
    file = client.post(f"/projects/{project_id}/graphics", files={"name": picture, "file": picture})
    assert (file.status_code, problems(file)) == (422, [("string_type", ["body", "name"])])
    assert client.get(f"/projects/{project_id}").json()["graphics"] == []

    for refused in (long, no_scene, missing, huge, file):
        assert secret not in refused.text and "aaaa" not in refused.text and "not read" not in refused.text
        assert len(refused.content) < 200
    # The log line says the same of each: where it is and what's wrong.
    said = [record.fields["error"] for record in records(logged, "request refused")]
    assert [each.split(": ")[0] for each in said] == [
        "body.username", "path.scene", "body.username", "body.username", "body.name"]
    assert said[3] == said[0] and not any(secret in each for each in said)


def test_a_number_json_doesnt_have_is_refused_like_any_value_the_api_doesnt_take(client, project_id):
    project, scenes = f"/projects/{project_id}", f"/projects/{project_id}/scenes"
    assert client.post(scenes, json={}).json() == {"number": 1}

    def refused(method: str, path: str, body: object) -> tuple[list, bool]:
        answer = client.request(method, path, content=json.dumps(body).encode(), headers=JSON)
        assert answer.status_code == 422, (body, answer.text)
        return problems(answer), answer.json()["outdated"]

    # Python reads NaN, Infinity and -Infinity as numbers (and writes them so), and JSON can't write them back:
    # wherever one is in a request that's refused, the answer says where the problem is as for any other value.
    for number in (float("nan"), float("inf"), float("-inf")):
        # Where a whole number, a number with limits, or text is expected. A number that isn't one is said to be
        # that, rather than past one of the limits.
        assert refused("POST", scenes, {"target_seconds": number}) == (
            [("finite_number", ["body", "target_seconds"])], False)
        assert refused("PUT", scenes + "/1/edges", {"opening": {"fade_seconds": number}, "ending": {}}) == (
            [("finite_number", ["body", "opening", "fade_seconds"])], False)
        assert refused("PATCH", project, {"title": number}) == ([("string_type", ["body", "title"])], False)
        # In a field the API doesn't know, as the whole body, and beside a field that's left out.
        assert refused("PATCH", project, {"titel": number}) == ([("extra_forbidden", ["body", "titel"])], True)
        assert refused("PATCH", project, number) == ([("model_attributes_type", ["body"])], False)
        assert refused("POST", "/auth/login", {"password": "p", "x": number}) == (
            [("missing", ["body", "username"]), ("extra_forbidden", ["body", "x"])], True)

    # Nothing was changed.
    assert [scene["number"] for scene in client.get(scenes).json()] == [1]
    assert client.get(scenes + "/1").json()["editing"]["opening"] == {"fade_seconds": 0, "black_seconds": 0}
    assert client.get(project).json()["title"] == "Test Movie"


def test_a_number_there_isnt_is_refused_where_a_number_has_no_upper_limit(client, pipeline, project_id):
    scene = f"/projects/{project_id}/scenes/1"
    assert client.post(f"/projects/{project_id}/scenes", json={}).json() == {"number": 1}
    editing = client.get(scene).json()["editing"]
    kling, kling_video = "/settings/prices/platforms/kling", "/settings/prices/models/kling/kling-4.0"

    def refused(path: str, body: object) -> tuple[list, bool]:
        answer = client.put(path, content=json.dumps(body).encode(), headers=JSON)
        assert answer.status_code == 422, (body, answer.text)
        return problems(answer), answer.json()["outdated"]

    # A number that only has to be at least 0, or has no limit at all, would take Infinity, and what's saved as JSON
    # can't hold it: it's refused as no number there is, like NaN and -Infinity, and so before its own limit.
    for number in (float("inf"), float("-inf"), float("nan")):
        for bed in ("music", "ambience"):
            for field in ("start_seconds", "end_seconds", "offset_seconds"):
                assert refused(scene + "/editing", {"editing": {bed: {field: number}}}) == (
                    [("finite_number", ["body", "editing", bed, field])], False), (number, bed, field)
        trimmed = {"editing": {"shots": {"shot_01": {"1": {"trim_start_seconds": number}}}}}
        assert refused(scene + "/editing", trimmed) == (
            [("finite_number", ["body", "editing", "shots", "shot_01", "1", "trim_start_seconds"])], False)
        # A plan's price, its allowance, its price by the plan's name, and a model's rate.
        assert refused(kling, {"billing": "allowance", "plan_price": number}) == (
            [("finite_number", ["body", "plan_price"])], False)
        assert refused(kling, {"billing": "allowance", "plan_price": 32, "allowance": number}) == (
            [("finite_number", ["body", "allowance"])], False)
        assert refused(kling, {"billing": "allowance", "plan_prices": {"pro": number}}) == (
            [("finite_number", ["body", "plan_prices", "pro"])], False)
        assert refused(kling_video, {"billing": "per_use", "rates": {"seconds": number}}) == (
            [("finite_number", ["body", "rates", "seconds"])], False)
    # A number too large to hold is read as Infinity.
    too_large = client.put(kling_video, content=b'{"billing": "per_use", "rates": {"seconds": 1e400}}', headers=JSON)
    assert (too_large.status_code, problems(too_large)) == (422, [("finite_number", ["body", "rates", "seconds"])])

    # Nothing was saved.
    assert client.get(scene).json()["editing"] == editing
    assert pipeline.settings.own() == []
    # A rate that is a number is.
    assert client.put(kling_video, json={"billing": "per_use", "rates": {"seconds": 0.12}}).status_code == 204
    assert [(own.name, own.value) for own in pipeline.settings.own()] == [
        ("kling/kling-4.0", {"per_use": {"seconds": 0.12}})]


def test_a_problem_is_written_whatever_it_was_made_with():
    error = RequestValidationError([
        {"type": "value_error", "loc": ("body", "na\ud800me", 2), "msg": "Value error, no \udfff here",
         "input": b"\xff", "ctx": {"error": ValueError("no")}},
        {"type": "missing", "loc": ("body", "title"), "msg": "Field required", "input": float("nan")},
        # What no problem of FastAPI's has: a part of where it is, or what's wrong, that isn't text or a whole number.
        {"type": None, "loc": ("body", float("nan"), b"\xff", None), "msg": ValueError("no \ud800")},
        {},
    ])
    written = _problems(error)
    assert written == [
        {"type": "value_error", "loc": ["body", "na\\ud800me", 2], "msg": "Value error, no \\udfff here"},
        {"type": "missing", "loc": ["body", "title"], "msg": "Field required"},
        {"type": "None", "loc": ["body", "nan", "b'\\xff'", "None"], "msg": "no \\ud800"},
        {"type": "", "loc": [], "msg": ""},
    ]
    # As an answer is written: nothing JSON doesn't have.
    assert json.loads(bytes(JSONResponse({"detail": written}).body)) == {"detail": written}


# What docs/api.md says a 422 has room for: its first problems, the first parts of where each is, and the first
# characters of a name there (or of a problem's kind) and of the words that say what's wrong.
LISTED, PARTS, NAME, WORDS = 10, 20, 100, 500


def test_a_refused_request_is_answered_and_logged_shortly_whatever_was_sent(client, logged):
    def refused(body: str):
        """The answer to a login with this body and what its log line says is wrong, once the answer and the line, in
        each of the log's formats, are seen to be short."""
        answer = client.post("/auth/login", content=body.encode(), headers=JSON)
        [line] = records(logged, "request refused")
        logged.clear()
        written = [len(answer.content), len(TextFormatter().format(line)), len(JsonFormatter().format(line))]
        assert answer.status_code == 422 and max(written) < 2_000, written
        return answer, line.fields["error"]

    # As many problems as a request has fields: a login of 989 KB with 100,000 fields the API doesn't know, and
    # without the two it needs. The first are listed, the fields it needs before the ones it doesn't know, and the
    # rest are counted.
    many, said = refused(json.dumps({str(n): 1 for n in range(100_000)}, separators=(",", ":")))
    assert problems(many) == [
        ("missing", ["body", "username"]), ("missing", ["body", "password"]),
        *[("extra_forbidden", ["body", str(n)]) for n in range(LISTED - 2)]]
    assert {key: value for key, value in many.json().items() if key != "detail"} == {
        "more": 99_992, "ref": REF, "outdated": True}
    assert said.endswith("body.7: Extra inputs are not permitted; and 99992 more")
    # A name as long as the request: one field the API doesn't know, of a megabyte. Its first characters are written,
    # and then how many more it had.
    cut = "a" * NAME + "[999900 more]"
    long, said = refused(json.dumps({"a" * 1_000_000: 1}))
    assert problems(long)[2:] == [("extra_forbidden", ["body", cut])]
    assert (long.json()["more"], long.json()["outdated"]) == (0, True)
    assert said.endswith(f"body.{cut}: Extra inputs are not permitted")
    # A place as deep as the request: text the database can't hold inside 5,000 lists. Its first parts are written,
    # and then how many more it had.
    deep, said = refused("[" * 5_000 + '"\\u0000"' + "]" * 5_000)
    assert problems(deep) == [("text_not_storable", ["body", *[0] * (PARTS - 1), "[4981 more]"])]
    assert (deep.json()["more"], deep.json()["outdated"]) == (0, False)
    assert said.startswith("body." + "0." * (PARTS - 1) + "[4981 more]: ")


def test_a_refused_request_lists_its_first_problems_and_counts_the_rest(client, pipeline, logged):
    def refused(plans: int, **beside):
        """The answer to a platform's prices with this many plans whose price isn't a number, and its log line's
        fields."""
        prices = {f"plan_{n:02}": "free" for n in range(plans)}
        answer = client.put("/settings/prices/platforms/kling", json={
            "billing": "allowance", "plan_prices": prices, **beside})
        assert answer.status_code == 422, answer.text
        [line] = records(logged, "request refused")
        logged.clear()
        return answer, line.fields

    def not_numbers(plans: int) -> list[tuple[str, list]]:
        return [("float_parsing", ["body", "plan_prices", f"plan_{n:02}"]) for n in range(plans)]

    # As many problems as are listed, or fewer: each is, in the order they were found, and none is left out.
    for plans in (LISTED - 1, LISTED):
        answer, fields = refused(plans)
        assert problems(answer) == not_numbers(plans)
        assert {key: value for key, value in answer.json().items() if key != "detail"} == {
            "more": 0, "ref": REF, "outdated": False}
        assert fields["error"].count("; ") == plans - 1 and "more" not in fields["error"]
    # One more: the first are listed, and the answer and the log line say how many there are besides.
    answer, fields = refused(LISTED + 1)
    assert problems(answer) == not_numbers(LISTED)
    assert (answer.json()["more"], answer.json()["outdated"]) == (1, False)
    assert fields["error"].count("; ") == LISTED and fields["error"].endswith("number; and 1 more")
    # A field the API doesn't know is said after the ones it does, so here it isn't listed: the page is out of date
    # all the same.
    answer, fields = refused(LISTED + 2, plan_pricez=1)
    assert problems(answer) == not_numbers(LISTED)
    assert (answer.json()["more"], answer.json()["outdated"], fields["outdated"]) == (3, True, True)
    assert fields["error"].endswith("number; and 3 more") and "plan_pricez" not in fields["error"]
    # Nothing was saved.
    assert pipeline.settings.own() == []


def test_a_problem_is_cut_to_what_an_answer_has_room_for():
    def written(*made: dict) -> list[dict]:
        return _problems(RequestValidationError(list(made)))

    def place(*parts: object) -> list:
        """Where a problem at these parts is written to be."""
        [problem] = written({"type": "missing", "loc": parts, "msg": "Field required"})
        assert (problem["type"], problem["msg"]) == ("missing", "Field required")
        return problem["loc"]

    # A name of as many characters as an answer has room for is whole. One of one more is cut, and says so; what
    # comes after it in the place is kept.
    assert place("body", "a" * NAME, "b", 3) == ["body", "a" * NAME, "b", 3]
    assert place("body", "a" * (NAME + 1), "b", 3) == ["body", "a" * NAME + "[1 more]", "b", 3]
    # It's cut as it was sent, and what's kept is then written as an answer can carry it: half of a surrogate pair is
    # one character of the name, the last one kept or the first one left out, and its escape is never cut in half.
    assert place("\ud800" + "a" * NAME) == ["\\ud800" + "a" * (NAME - 1) + "[1 more]"]
    assert place("a" * (NAME - 1) + "\ud800" + "bb") == ["a" * (NAME - 1) + "\\ud800[2 more]"]
    assert place("a" * NAME + "\ud800") == ["a" * NAME + "[1 more]"]
    # What isn't text is cut as the text it's written as.
    assert place("body", b"a" * 200) == ["body", "b'" + "a" * (NAME - 2) + "[103 more]"]
    # A place of as many parts as an answer has room for is whole. One of one more is cut, and says so as a last
    # part; a position is still the whole number it was.
    assert place("body", *range(PARTS - 1)) == ["body", *range(PARTS - 1)]
    one_more = place("body", *range(PARTS))
    assert one_more == ["body", *range(PARTS - 1), "[1 more]"]
    assert [type(part) for part in one_more] == [str, *[int] * (PARTS - 1), str]
    # A long name in a long place: both are cut.
    both = place(*["a" * (NAME + 5)] * (PARTS + 3))
    assert both == [*["a" * NAME + "[5 more]"] * PARTS, "[3 more]"]
    # A problem's kind is cut like a name, and its words where they are longer than any of FastAPI's.
    kinds = written(
        {"type": "k" * NAME, "loc": ("body",), "msg": "w" * WORDS},
        {"type": "k" * (NAME + 1), "loc": ("body",), "msg": "w" * (WORDS + 1)},
        {"type": ValueError("k" * (NAME + 2)), "loc": ("body",), "msg": ValueError("\udfff" + "w" * (WORDS + 2))},
    )
    assert kinds == [
        {"type": "k" * NAME, "loc": ["body"], "msg": "w" * WORDS},
        {"type": "k" * NAME + "[1 more]", "loc": ["body"], "msg": "w" * WORDS + "[1 more]"},
        {"type": "k" * NAME + "[2 more]", "loc": ["body"], "msg": "\\udfff" + "w" * (WORDS - 1) + "[3 more]"},
    ]
    # The first problems are the ones written, in the order they were made.
    first = written(*[{"type": "missing", "loc": ("body", n), "msg": "Field required"} for n in range(LISTED + 5)])
    assert [problem["loc"] for problem in first] == [["body", n] for n in range(LISTED)]
    # As an answer is written: nothing JSON doesn't have.
    detail = [*kinds, *first, {"type": "missing", "loc": both, "msg": "Field required"}]
    assert json.loads(bytes(JSONResponse({"detail": detail}).body)) == {"detail": detail}
