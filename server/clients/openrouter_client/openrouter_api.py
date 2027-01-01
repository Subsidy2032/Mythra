"""Calls OpenRouter over HTTP: a video job is created with a JSON request, polled until it ends, and its video
downloaded.

See https://openrouter.ai/docs/api_reference/videos.md for the jobs, and .../errors-and-debugging.md and .../limits.md
for the errors (all read 2027-01-01).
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
    RateLimit,
    error_answer,
    http_kind,
    http_out_of_credit,
    http_passes,
    http_refused_key,
    not_reached,
    passes,
)
from server.clients.rate_limits import asked_again, file_rate_limit, rate_limit_of, retry_after

API_URL = "https://openrouter.ai/api/v1"
VIDEOS_URL = f"{API_URL}/videos"
# The documentation asks for a look every 10 to 30 seconds.
POLL_SECONDS = 10
# A job queued behind others on a busy day can take many minutes; this is when to stop waiting for it.
JOB_TIMEOUT_SECONDS = 1800
REQUEST_TIMEOUT_SECONDS = 120
FINISHED = {"completed", "failed", "cancelled", "expired"}

# What a refusal's metadata says of a content check: OpenRouter's own error types, and Alibaba's code for one.
REFUSED_TYPES = ("content_policy_violation", "refusal")
REFUSED_CODES = ("DataInspectionFailed", "data_inspection_failed")
# A failed job only has a sentence, with no code: what one says when a content check stopped it, in lower case. The
# first is from OpenRouter's documentation, the second is Alibaba's code.
REFUSED_WORDS = ("content moderation", "datainspectionfailed")
# Where a spending limit was met (metadata's limit_source): the credit held for jobs under way, which comes back as
# they end, and the limits set on the key, its workspace or its member, apart from the account's credits.
HELD_FOR_JOBS = "openrouter_in_flight_budget"
SPENDING_LIMITS = ("openrouter_key_limit", "openrouter_guardrail_budget", "openrouter_workspace_budget")

LIMIT_SPENT = (
    "the spending limit set for its API key is used up. Raise it on OpenRouter, or wait for it to start again."
)
NO_PROVIDER = (
    "it has no provider for this model that the account's settings allow. Check the account's privacy and provider "
    "settings on OpenRouter."
)


class OpenRouterApiError(ProviderError):
    """OpenRouter couldn't be reached, refused the request, or the job failed."""

    PROVIDER = "OpenRouter"


def create_video(key: str, body: dict[str, Any]) -> str:
    """Start a video job from a JSON request; its ID."""
    return _request(key, VIDEOS_URL, json.dumps(body).encode())["id"]


def wait_for(key: str, job_id: str) -> dict[str, Any]:
    """The job once it has ended (completed, failed, cancelled or expired). The job is paid for, so its status is asked
    for again after a rate limit, for as long as the job is waited for, and after a failure that passes, for a few
    minutes (asked_again)."""
    deadline = time.monotonic() + JOB_TIMEOUT_SECONDS
    ask = functools.partial(_request, key, _job_url(job_id))
    while True:
        job = asked_again(ask, deadline)
        if job["status"] in FINISHED:
            return job
        if time.monotonic() > deadline:
            raise OpenRouterApiError("busy", f"OpenRouter job {job_id} didn't finish in {JOB_TIMEOUT_SECONDS} s")
        time.sleep(POLL_SECONDS)


def check_key(key: str) -> None:
    """Asks what the key may spend, which costs nothing."""
    _request(key, f"{API_URL}/key")


def video_url(job_id: str) -> str:
    """Where a completed job's video is. The job also gives links, signed ones only at times; this one always works, and
    is known to be OpenRouter's own, so it can be sent the key."""
    return f"{_job_url(job_id)}/content?index=0"


def download(key: str, url: str) -> bytes:
    """A completed job's video (video_url), asked again for a few minutes after a rate limit or a failure that
    passes."""
    return asked_again(functools.partial(_download, key, url))


def _job_url(job_id: str) -> str:
    return f"{VIDEOS_URL}/{urllib.parse.quote(job_id, safe='')}"


def _download(key: str, url: str) -> bytes:
    request = urllib.request.Request(url)
    # Not sent on to another address, should the answer be a redirect to where the file is stored.
    request.add_unredirected_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except NO_ANSWER as error:
        detail = f"OpenRouter's video couldn't be downloaded: its server {not_reached(error)}"
        # A 409 says the model's provider doesn't have the file ready yet, though the job is completed.
        passing = passes(error) or (isinstance(error, urllib.error.HTTPError) and error.code == 409)
        raise OpenRouterApiError("busy", detail, rate_limit=file_rate_limit(error), passing=passing) from error


def _request(key: str, url: str, body: bytes | None = None) -> Any:
    """The API's answer. Only the request that creates a job has a body."""
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _refusal(error, submits=body is not None) from error
    except NO_ANSWER as error:
        raise OpenRouterApiError("busy", f"OpenRouter {not_reached(error)}", passing=passes(error)) from error


def _refusal(refused: urllib.error.HTTPError, *, submits: bool) -> OpenRouterApiError:
    """The error for a request OpenRouter refused, from its HTTP status and its answer's error ({"code", "message",
    "metadata"}; the code is the status again). submits: whether the request asked for something to be made."""
    status, error = refused.code, _mapping(_mapping(error_answer(refused)).get("error"))
    message, metadata = error.get("message"), _mapping(error.get("metadata"))
    limit = metadata.get("limit_source")
    kind, advice = http_kind(status), None
    rate_limit = rate_limit_of(status, refused.headers, nothing_made=submits)
    if _content_refused(metadata):
        kind = "refused"
    elif limit == HELD_FOR_JOBS:
        # Waited out as a rate limit is: the jobs under way hold credit until they end.
        kind, rate_limit = "busy", RateLimit(retry_after(refused.headers), nothing_made=submits)
    elif limit in SPENDING_LIMITS:
        kind, advice = "setup", LIMIT_SPENT
    elif status == 404 and submits:
        kind, advice = "setup", NO_PROVIDER
    return OpenRouterApiError(
        kind,
        f"OpenRouter refused the request (HTTP {status}): {message or refused.reason or 'no details'}",
        message,
        out_of_credit=http_out_of_credit(status) and advice is None,
        # With a provider's name, it's that provider refusing a key of its own kept on OpenRouter.
        api_key="refused" if http_refused_key(status) and "provider_name" not in metadata else None,
        advice=advice,
        rate_limit=rate_limit,
        passing=http_passes(status),
    )


def _content_refused(metadata: dict[str, Any]) -> bool:
    """Whether a refusal is about what was asked for: OpenRouter's own check lists its reasons."""
    return (
        bool(metadata.get("reasons"))
        or metadata.get("error_type") in REFUSED_TYPES
        or metadata.get("provider_code") in REFUSED_CODES
    )


def failed_kind(job: dict[str, Any]) -> ProblemKind:
    """The kind of problem a job that ended without a video had."""
    if job["status"] == "expired":
        return "busy"
    said = str(job.get("error") or "").lower()
    return "refused" if any(words in said for words in REFUSED_WORDS) else "failed"


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}
