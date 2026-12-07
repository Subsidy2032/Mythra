"""Calls BytePlus ModelArk over HTTP: a video task is created with a JSON request, polled until it ends, and its video
downloaded.

The documentation (https://docs.byteplus.com/en/docs/ModelArk) is drawn in the browser, so the request and answer
fields, task statuses and error codes here follow BytePlus's own ComfyUI integration
(https://github.com/byteplus-sa/ComfyUI-BytePlus-ModelArk, 2026-11-28), which calls the same API.
"""

import json
import time
import urllib.error
import urllib.request
from typing import Any

from server.clients.errors import ProblemKind, ProviderError, http_kind

# Singapore (ap-southeast-1), where the account's key and models are. A key only works in its own region.
API_URL = "https://ark.ap-southeast.bytepluses.com/api/v3"
TASKS_PATH = "/contents/generations/tasks"
# The API has no long-poll, so the task's status is asked for this often.
POLL_SECONDS = 5
# A task queued behind others on a busy day can take many minutes; this is when to stop waiting for it.
TASK_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"succeeded", "failed", "cancelled", "expired"}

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
    "OutputAudioSensitiveContentDetected": "refused",
    "InputMediaMayContainRealPerson": "refused",
}


class ModelArkApiError(ProviderError):
    """ModelArk couldn't be reached, refused the request, or the task failed."""

    PROVIDER = "BytePlus"


def create_task(key: str, body: dict[str, Any]) -> str:
    """Start a video task from a JSON request; its ID."""
    return _request(key, API_URL + TASKS_PATH, json.dumps(body).encode())["id"]


def wait_for(key: str, task_id: str) -> dict[str, Any]:
    """The task once it has ended (succeeded, failed, cancelled or expired)."""
    deadline = time.monotonic() + TASK_TIMEOUT_SECONDS
    while True:
        task = _request(key, f"{API_URL}{TASKS_PATH}/{task_id}")
        if task["status"] in FINISHED:
            return task
        if time.monotonic() > deadline:
            raise ModelArkApiError("busy", f"BytePlus task {task_id} didn't finish in {TASK_TIMEOUT_SECONDS} s")
        time.sleep(POLL_SECONDS)


def download(url: str) -> bytes:
    """A finished task's video, from the link it gives (no key needed; it lasts 24 hours)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.URLError as error:
        raise ModelArkApiError("busy", f"BytePlus's video couldn't be downloaded: {error}") from error


def code_kind(code: Any, fallback: ProblemKind) -> ProblemKind:
    """The kind of problem an error code says, or fallback for a code it doesn't know (or none)."""
    if isinstance(code, str):
        for known, kind in CODE_KINDS.items():
            if code == known or code.startswith(known + "."):
                return kind
    return fallback


def _request(key: str, url: str, body: bytes | None = None) -> Any:
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _refusal(error.code, _error(error), error.reason) from error
    except urllib.error.URLError as error:
        raise ModelArkApiError("busy", f"BytePlus isn't reachable: {error.reason}") from error


def _refusal(status: int, error: dict[str, Any], fallback: str) -> ModelArkApiError:
    """The error for a request ModelArk refused: its answer's error ({"code", "message"}) and HTTP status."""
    code, message = error.get("code"), error.get("message")
    said = f"{message or fallback or 'no details'} ({code or 'no code'})"
    return ModelArkApiError(
        code_kind(code, http_kind(status)), f"BytePlus refused the request (HTTP {status}): {said}", message
    )


def _error(error: urllib.error.HTTPError) -> dict[str, Any]:
    """The error in a refusal's answer, {"error": {"code", "message", ...}}, or nothing when it has none."""
    try:
        answer = json.load(error)
    except (ValueError, AttributeError):
        return {}
    found = answer.get("error") if isinstance(answer, dict) else None
    return found if isinstance(found, dict) else {}
