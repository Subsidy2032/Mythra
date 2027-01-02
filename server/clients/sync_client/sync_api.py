"""Calls the sync.so API over HTTP: a lip sync job is created with its files, polled until it ends, and its output
downloaded.

See https://sync.so/docs/api-reference/api/generate-api/create-with-files and .../get.
"""

import functools
import json
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

from server.clients.errors import (
    NO_ANSWER,
    ProviderError,
    error_answer,
    http_kind,
    http_out_of_credit,
    http_passes,
    http_refused_key,
    not_reached,
    passes,
)
from server.clients.rate_limits import asked_again, file_rate_limit, rate_limit_of

API_URL = "https://api.sync.so/v2"
# Each status request waits up to this long for the job to change (the API's longest long-poll).
WAIT_SECONDS = 10
# A job queued behind others on a busy day can take minutes; this is when to stop waiting for it.
JOB_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"COMPLETED", "FAILED", "REJECTED"}
# Cloudflare in front of sync.so refuses Python's default user agent (403, "error code: 1010").
USER_AGENT = "Mythra"


class SyncApiError(ProviderError):
    """sync.so couldn't be reached, refused the request, or the job failed."""

    PROVIDER = "sync.so"


def create_generation(key: str, fields: dict[str, str], files: dict[str, tuple[str, str, bytes]]) -> dict[str, Any]:
    """Start a job from form fields and files (by field: file name, media type and contents); its first status."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (file_name, media_type, data) in files.items():
        header = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{file_name}"\r\n'
            f"Content-Type: {media_type}\r\n\r\n"
        )
        parts.append(header.encode() + data + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return _request(key, f"{API_URL}/generate", body, f"multipart/form-data; boundary={boundary}")


def wait_for(key: str, generation: dict[str, Any]) -> dict[str, Any]:
    """The job's status once it has ended (completed, failed or rejected). The job is paid for, so its status is asked
    for again after a rate limit, for as long as the job is waited for, and after a failure that passes, for a few
    minutes (asked_again)."""
    deadline = time.monotonic() + JOB_TIMEOUT_SECONDS
    ask = functools.partial(_request, key, f"{API_URL}/generate/{generation['id']}?wait=true&timeout={WAIT_SECONDS}")
    while generation["status"] not in FINISHED:
        if time.monotonic() > deadline:
            raise SyncApiError("busy", f"sync.so job {generation['id']} didn't finish in {JOB_TIMEOUT_SECONDS} s")
        generation = asked_again(ask, deadline)
    return generation


def check_key(key: str) -> None:
    """Asks for a job that doesn't exist, which costs nothing: sync.so checks the key first, so a key it takes gets
    "not found" (404) and one it refuses 401."""
    try:
        _request(key, f"{API_URL}/generate/{uuid.UUID(int=0)}")
    except SyncApiError as error:
        if error.kind != "setup" and "(HTTP 404)" in str(error):
            return
        raise


def download(url: str) -> bytes:
    """A finished job's output, from the URL it gives (no key needed), asked again for a few minutes after a rate
    limit or a failure that passes."""
    return asked_again(functools.partial(_download, url))


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except NO_ANSWER as error:
        detail = f"sync.so's output couldn't be downloaded: its server {not_reached(error)}"
        raise SyncApiError("busy", detail, rate_limit=file_rate_limit(error), passing=passes(error)) from error


def _request(key: str, url: str, body: bytes | None = None, content_type: str | None = None) -> Any:
    """The API's answer. Only the request that creates a job has a body."""
    headers = {"x-api-key": key, "User-Agent": USER_AGENT} | ({"Content-Type": content_type} if content_type else {})
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = f"sync.so refused the request (HTTP {error.code}): {_error_text(error)}"
        # A 401 is only ever about the key (from the documentation, read 2026-12-28, not met in a call).
        raise SyncApiError(
            http_kind(error.code), detail, out_of_credit=http_out_of_credit(error.code),
            api_key="refused" if http_refused_key(error.code) else None,
            rate_limit=rate_limit_of(error.code, error.headers, nothing_made=body is not None),
            passing=http_passes(error.code),
        ) from error
    except NO_ANSWER as error:
        raise SyncApiError("busy", f"sync.so {not_reached(error)}", passing=passes(error)) from error


def _error_text(error: urllib.error.HTTPError) -> str:
    body = error_answer(error)
    if body is None:
        return error.reason or "no details"
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error") or body.get("detail") or body)
    return str(body)
