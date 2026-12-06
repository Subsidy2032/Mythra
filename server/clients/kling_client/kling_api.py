"""Calls the Kling API over HTTP: a task is created with a JSON request, polled until it ends, and its output
downloaded.

See https://kling.ai/document-api/api/get-started/authentication and .../api/video/4-0/video-omni.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API_URL = "https://api-singapore.klingai.com"
# The API has no long-poll, so the task's status is asked for this often.
POLL_SECONDS = 10
# A task queued behind others on a busy day can take many minutes; this is when to stop waiting for it.
TASK_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"succeeded", "failed"}


class KlingApiError(RuntimeError):
    """The Kling API couldn't be reached, refused the request, or the task failed."""


def create_task(key: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Start a task from a JSON request to path (such as "/omni-video/kling-4.0"); its first status."""
    return _request(key, API_URL + path, json.dumps(body).encode())


def wait_for(key: str, task: dict[str, Any]) -> dict[str, Any]:
    """The task's status once it has ended (succeeded or failed)."""
    deadline = time.monotonic() + TASK_TIMEOUT_SECONDS
    while task["status"] not in FINISHED:
        if time.monotonic() > deadline:
            raise KlingApiError(f"Kling task {task['id']} didn't finish in {TASK_TIMEOUT_SECONDS} s")
        time.sleep(POLL_SECONDS)
        [task] = _request(key, f"{API_URL}/tasks?{urllib.parse.urlencode({'task_ids': task['id']})}")
    return task


def get(key: str, path: str, query: dict[str, Any] | None = None) -> Any:
    """The data in the answer to a GET of path (such as "/v1/general/presets-voices")."""
    url = API_URL + path + (f"?{urllib.parse.urlencode(query)}" if query else "")
    return _request(key, url)


def download(url: str) -> bytes:
    """A finished task's output, from the URL it gives (no key needed)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.URLError as error:
        raise KlingApiError(f"Kling's output couldn't be downloaded: {error}") from error


def _request(key: str, url: str, body: bytes | None = None) -> Any:
    """The data in the API's answer. A refusal can come as an HTTP error or as a nonzero code in the answer."""
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        raise KlingApiError(f"Kling refused the request (HTTP {error.code}): {_error_text(error)}") from error
    except urllib.error.URLError as error:
        raise KlingApiError(f"Kling isn't reachable: {error.reason}") from error
    if answer.get("code") != 0:
        raise KlingApiError(f"Kling refused the request: {_message(answer)}")
    return answer["data"]


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        return _message(json.load(error))
    except (ValueError, AttributeError):
        return error.reason or "no details"


def _message(answer: dict[str, Any]) -> str:
    """The answer's message with its code (see https://kling.ai/document-api/api/get-started/error-codes)."""
    return f"{answer.get('message') or 'no details'} (code {answer.get('code')})"
