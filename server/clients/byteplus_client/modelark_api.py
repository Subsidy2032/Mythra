"""Calls BytePlus ModelArk over HTTP: a video task is created with a JSON request, polled until it ends, and its video
downloaded; an image is asked for with a JSON request, and comes back in the answer.

The documentation (https://docs.byteplus.com/en/docs/ModelArk) is drawn in the browser, so the video task's request
and answer fields, statuses and error codes here follow BytePlus's own ComfyUI integration
(https://github.com/byteplus-sa/ComfyUI-BytePlus-ModelArk, 2026-11-28), which calls the same API. The image request
follows the API reference as ModelArk's console serves it
(https://ai.byteplus.com/ark/region:ap-southeast-1/docs/image-generation-api, read 2026-12-23).
"""

import functools
import json
import time
import urllib.error
import urllib.request
from collections.abc import Iterable
from typing import Any

from server.clients.errors import (
    NO_ANSWER,
    ProblemKind,
    ProviderError,
    error_answer,
    http_kind,
    http_out_of_credit,
    http_passes,
    not_reached,
    passes,
)
from server.clients.rate_limits import asked_again, file_rate_limit, rate_limit_of

# Singapore (ap-southeast-1), where the account's key and models are. A key only works in its own region.
API_URL = "https://ark.ap-southeast.bytepluses.com/api/v3"
TASKS_PATH = "/contents/generations/tasks"
IMAGES_PATH = "/images/generations"
# The API has no long-poll, so the task's status is asked for this often.
POLL_SECONDS = 5
# A task queued behind others on a busy day can take many minutes; this is when to stop waiting for it.
TASK_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"succeeded", "failed", "cancelled", "expired"}
# The task asked for when checking a key, which never exists, and what the refusal of a task that doesn't exist says.
CHECK_TASK_ID = "cgt-mythra-key-check"
NOT_FOUND = "(HTTP 404)"

# What ModelArk's error codes say, by the start of the code ("RateLimitExceeded.EndpointRPMExceeded" is a
# RateLimitExceeded): the account (its key, its balance, a model not activated, the trial quota or the Safe
# Experience Mode's limit), its rate limits and servers, and its content checks, which refuse what goes in (a real
# person in an image, say) or what came out. Other codes (InvalidParameter, MediaInvalid) are a request Mythra built.
CODE_KINDS: dict[str, ProblemKind] = {
    "AuthenticationError": "setup",
    "AccessDenied": "setup",
    "AccountOverdueError": "setup",
    "ServiceOverdue": "setup",
    "ServiceNotOpen": "setup",
    "ModelNotOpen": "setup",
    "QuotaExceeded": "setup",
    "SetLimitExceeded": "setup",
    "RateLimitExceeded": "busy",
    "ServerOverloaded": "busy",
    "InternalServiceError": "busy",
    "SensitiveContentDetected": "refused",
    "InputTextSensitiveContentDetected": "refused",
    "InputImageSensitiveContentDetected": "refused",
    "OutputVideoSensitiveContentDetected": "refused",
    "OutputImageSensitiveContentDetected": "refused",
    "OutputAudioSensitiveContentDetected": "refused",
    "InputMediaMayContainRealPerson": "refused",
}
# The codes among those that say the account is out of credit: in arrears, or its trial quota used up.
OUT_OF_CREDIT_CODES = ("AccountOverdueError", "ServiceOverdue", "QuotaExceeded")
# The codes among those that say the key itself is refused. A 401 alone doesn't: an account that's suspended gives one
# too, as InvalidAccountStatus (from the documentation, read 2026-12-28, not met in a call).
REFUSED_KEY_CODES = ("AuthenticationError",)


class ModelArkApiError(ProviderError):
    """ModelArk couldn't be reached, refused the request, or the task failed."""

    PROVIDER = "BytePlus"


def create_task(key: str, body: dict[str, Any]) -> str:
    """Start a video task from a JSON request; its ID."""
    return _request(key, API_URL + TASKS_PATH, json.dumps(body).encode())["id"]


def generate_image(key: str, body: dict[str, Any]) -> dict[str, Any]:
    """Ask for an image with a JSON request; the answer, with the image in it."""
    return _request(key, API_URL + IMAGES_PATH, json.dumps(body).encode())


def wait_for(key: str, task_id: str) -> dict[str, Any]:
    """The task once it has ended (succeeded, failed, cancelled or expired). The task is paid for, so its status is
    asked for again after a rate limit, for as long as the task is waited for, and after a failure that passes, for a
    few minutes (asked_again)."""
    deadline = time.monotonic() + TASK_TIMEOUT_SECONDS
    ask = functools.partial(_request, key, f"{API_URL}{TASKS_PATH}/{task_id}")
    while True:
        task = asked_again(ask, deadline)
        if task["status"] in FINISHED:
            return task
        if time.monotonic() > deadline:
            raise ModelArkApiError("busy", f"BytePlus task {task_id} didn't finish in {TASK_TIMEOUT_SECONDS} s")
        time.sleep(POLL_SECONDS)


def check_key(key: str) -> None:
    """Asks for a task that doesn't exist, which costs nothing: ModelArk checks the key first, so a key it takes gets
    "not found" and one it refuses an AuthenticationError."""
    try:
        _request(key, f"{API_URL}{TASKS_PATH}/{CHECK_TASK_ID}")
    except ModelArkApiError as error:
        if error.kind != "setup" and NOT_FOUND in str(error):
            return
        raise


def download(url: str) -> bytes:
    """A finished task's video, from the link it gives (no key needed; it lasts 24 hours), asked again for a few minutes
    after a rate limit or a failure that passes."""
    return asked_again(functools.partial(_download, url))


def _download(url: str) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except NO_ANSWER as error:
        detail = f"BytePlus's video couldn't be downloaded: its server {not_reached(error)}"
        raise ModelArkApiError("busy", detail, rate_limit=file_rate_limit(error), passing=passes(error)) from error


def code_kind(code: Any, fallback: ProblemKind) -> ProblemKind:
    """The kind of problem an error code says, or fallback for a code it doesn't know (or none)."""
    for known, kind in CODE_KINDS.items():
        if _coded(code, (known,)):
            return kind
    return fallback


def _coded(code: Any, known: Iterable[str]) -> bool:
    """Whether an error code is one of known, or starts with one ("QuotaExceeded.Trial" is a QuotaExceeded)."""
    return isinstance(code, str) and any(code == each or code.startswith(each + ".") for each in known)


def _request(key: str, url: str, body: bytes | None = None) -> Any:
    """The API's answer. Only a request that asks for something to be made, a video task or an image, has a body."""
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _refusal(error, submits=body is not None) from error
    except NO_ANSWER as error:
        raise ModelArkApiError("busy", f"BytePlus {not_reached(error)}", passing=passes(error)) from error


def _refusal(refused: urllib.error.HTTPError, *, submits: bool) -> ModelArkApiError:
    """The error for a request ModelArk refused, from its HTTP status and its answer's error ({"code", "message"}).
    submits: whether the request asked for something to be made."""
    status, error = refused.code, _error(refused)
    code, message = error.get("code"), error.get("message")
    said = f"{message or refused.reason or 'no details'} ({code or 'no code'})"
    return ModelArkApiError(
        code_kind(code, http_kind(status)),
        f"BytePlus refused the request (HTTP {status}): {said}",
        message,
        out_of_credit=_coded(code, OUT_OF_CREDIT_CODES) or http_out_of_credit(status),
        api_key="refused" if _coded(code, REFUSED_KEY_CODES) else None,
        rate_limit=rate_limit_of(status, refused.headers, nothing_made=submits),
        passing=http_passes(status),
    )


def _error(error: urllib.error.HTTPError) -> dict[str, Any]:
    """The error in a refusal's answer, {"error": {"code", "message", ...}}, or nothing when it has none."""
    answer = error_answer(error)
    found = answer.get("error") if isinstance(answer, dict) else None
    return found if isinstance(found, dict) else {}
