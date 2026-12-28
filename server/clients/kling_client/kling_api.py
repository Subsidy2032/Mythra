"""Calls the Kling API over HTTP: a task is created with a JSON request, polled until it ends, and its output
downloaded.

See https://kling.ai/document-api/api/get-started/authentication and .../api/video/4-0/video-omni.
"""

import functools
import json
import time
import urllib.error
import urllib.parse
import urllib.request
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
from server.clients.rate_limits import Headers, asked_again, file_rate_limit, rate_limit_of

API_URL = "https://api-singapore.klingai.com"
# The API has no long-poll, so the task's status is asked for this often.
POLL_SECONDS = 10
# A task queued behind others on a busy day can take many minutes; this is when to stop waiting for it.
TASK_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"succeeded", "failed"}
# The codes that say its servers failed for a moment.
SERVER_CODES = range(5000, 6000)

# What each of Kling's error codes says (https://kling.ai/document-api/api/get-started/error-codes): 1000-1004 the
# key, 1100-1103 the account (in arrears, out of credits), 1200-1203 the request, 1300 and 1301 its platform and
# content rules, 1302 and 1303 its rate limits, 1304 its IP allowlist, and 5000-5002 its servers.
CODE_KINDS: tuple[tuple[range, ProblemKind], ...] = (
    (range(1000, 1200), "setup"),
    (range(1200, 1300), "invalid"),
    (range(1300, 1302), "refused"),
    (range(1302, 1304), "busy"),
    (range(1304, 1305), "setup"),
    (SERVER_CODES, "busy"),
)
# The account's codes that say it's out of credit: in arrears (1101), or its balance or resource pack used up (1102).
OUT_OF_CREDIT_CODES = (1101, 1102)
# The codes that say the key itself is refused, not the account or the IP allowlist (from the error codes page, read
# 2026-12-28, not met in a call).
KEY_CODES = range(1000, 1005)
# Its rate limits' codes: too many requests, and more tasks at once than the account's resource pack runs. They say so
# whatever HTTP status they come with (from the error codes page, read 2026-12-25, not met in a call).
RATE_LIMIT_CODES = (1302, 1303)


class KlingApiError(ProviderError):
    """The Kling API couldn't be reached, refused the request, or the task failed."""

    PROVIDER = "Kling"


def create_task(key: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Start a task from a JSON request to path (such as "/omni-video/kling-4.0"); its first status."""
    return _request(key, API_URL + path, json.dumps(body).encode())


def wait_for(key: str, task: dict[str, Any]) -> dict[str, Any]:
    """The task's status once it has ended (succeeded or failed). The task is paid for, so its status is asked for
    again after a rate limit, for as long as the task is waited for, and after a failure that passes, for a few minutes
    (asked_again)."""
    deadline = time.monotonic() + TASK_TIMEOUT_SECONDS
    ask = functools.partial(_request, key, f"{API_URL}/tasks?{urllib.parse.urlencode({'task_ids': task['id']})}")
    while task["status"] not in FINISHED:
        if time.monotonic() > deadline:
            raise KlingApiError("busy", f"Kling task {task['id']} didn't finish in {TASK_TIMEOUT_SECONDS} s")
        time.sleep(POLL_SECONDS)
        [task] = asked_again(ask, deadline)
    return task


def get(key: str, path: str, query: dict[str, Any] | None = None) -> Any:
    """The data in the answer to a GET of path (such as "/v1/general/presets-voices")."""
    url = API_URL + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
    return _request(key, url)


def download(url: str) -> bytes:
    """A finished task's output, from the URL it gives (no key needed), asked again for a few minutes after a rate
    limit or a failure that passes."""
    return asked_again(functools.partial(_download, url))


def _download(url: str) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except NO_ANSWER as error:
        detail = f"Kling's output couldn't be downloaded: its server {not_reached(error)}"
        raise KlingApiError("busy", detail, rate_limit=file_rate_limit(error), passing=passes(error)) from error


def _request(key: str, url: str, body: bytes | None = None) -> Any:
    """The data in the API's answer. A refusal can come as an HTTP error or as a nonzero code in the answer. Only the
    request that creates a task has a body."""
    submits = body is not None
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        answer = error_answer(error)
        answer = answer if isinstance(answer, dict) else None
        raise _refusal(error.code, answer, error.reason, headers=error.headers, submits=submits) from error
    except NO_ANSWER as error:
        raise KlingApiError("busy", f"Kling {not_reached(error)}", passing=passes(error)) from error
    if answer.get("code") != 0:
        raise _refusal(None, answer, submits=submits)
    return answer["data"]


def _refusal(
    status: int | None,
    answer: dict[str, Any] | None,
    fallback: str | None = None,
    *,
    headers: Headers | None = None,
    submits: bool,
) -> KlingApiError:
    """The error for a request Kling refused, with an HTTP status (None when it came as a code in a 200 answer).
    submits: whether the request was the one that creates a task."""
    code = answer.get("code") if answer else None
    kind: ProblemKind = "invalid" if status is None else http_kind(status)
    for codes, coded in CODE_KINDS:
        if isinstance(code, int) and code in codes:
            kind = coded
    http = f" (HTTP {status})" if status is not None else ""
    said = _message(answer) if answer else fallback or "no details"
    return KlingApiError(
        kind,
        f"Kling refused the request{http}: {said}",
        answer.get("message") if answer else None,
        out_of_credit=code in OUT_OF_CREDIT_CODES or (status is not None and http_out_of_credit(status)),
        api_key="refused" if code in KEY_CODES else None,
        rate_limit=rate_limit_of(429 if code in RATE_LIMIT_CODES else status, headers, nothing_made=submits),
        passing=code in SERVER_CODES or (status is not None and http_passes(status)),
    )


def _message(answer: dict[str, Any]) -> str:
    """The answer's message with its code (see https://kling.ai/document-api/api/get-started/error-codes)."""
    return f"{answer.get('message') or 'no details'} (code {answer.get('code')})"
