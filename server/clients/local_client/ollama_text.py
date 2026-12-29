"""Runs text models with Ollama, a separate service (the ollama service in compose.gpu.yaml) reached over HTTP.

Each request unloads the model when it's done (keep_alive 0), so it doesn't hold VRAM that image models need.

Where models are listed and chosen, pulled() says which models Ollama has, as it said within the last few seconds.
"""

import http.client
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from server.clients.errors import ProviderError, error_answer, http_kind, not_reached
from server.config import get_settings

# Tokens of context: script prompts carry the project's documents, up to 60,000 characters, besides the bible.
CONTEXT_TOKENS = 32768
# The longest wait for each read. The answer isn't streamed, so nothing comes until it's whole, and this limits the
# whole answer: loading the model and writing a whole scene can take minutes on a busy GPU.
TIMEOUT_SECONDS = 600
# How long a page waits to hear which models Ollama has, and how long what it heard is kept. Ollama lists them in
# milliseconds, so it's asked again soon: once it's started, or a model is pulled, the next look says so.
LIST_SECONDS = 1.0
KEPT_SECONDS = 10.0

# Why the models can't run while Ollama isn't there, in words for the person, to follow the model's name. It names the
# setting rather than the address in it, which everyone who can choose a model or run a step would see.
NOT_ANSWERING = "runs on Ollama, which isn't answering at MYTHRA_OLLAMA_URL"

# What a step says to do about it.
START_OLLAMA = (
    f"it {NOT_ANSWERING}. Start Ollama (with compose.gpu.yaml: docker compose up -d ollama), or correct the address if "
    "it's elsewhere, and try again."
)

# What a request that took too long says to do. Mythra can't tell a GPU that was taken from a model that's always this
# slow here, so it says both.
TOO_SLOW = (
    "it took too long to answer, so it was given up on. That can happen while something else uses the GPU: try again "
    "in a few minutes. If it keeps happening, the model may be running on the CPU, which is much slower (see "
    "docs/local-models.md), or be too slow for this machine: choose another text model."
)

# What a proxy in front of Ollama answers when it stops waiting for it: 504, or Cloudflare's 524. Many wait a minute
# unless they're told otherwise, and some answer the same when Ollama's machine is off, so it says to look at both.
PROXY_GAVE_UP = (504, 524)
PROXY_WAITED = (
    "a proxy between Mythra and its Ollama stopped waiting for the answer. Check that Ollama is running, and that the "
    "proxy waits long enough, since writing a scene can take minutes (see docs/local-models.md). Then try again."
)


class OllamaError(ProviderError):
    """Ollama couldn't be reached, refused the request, or stopped before it answered. It runs beside Mythra, so it not
    being there, or not having the model, is Mythra's setup, with advice on what to do about it. Once it took the
    request, being too slow or stopping partway is busy: trying again may work. Being too slow has advice too, for when
    it doesn't."""

    PROVIDER = "The local text model"


def address() -> str:
    """Where Ollama is (MYTHRA_OLLAMA_URL), without what a request drops from it, so it can be compared with where an
    answer came from."""
    return get_settings().mythra_ollama_url.strip().rstrip("/")


# A user name or password before the host, up to the last @ there. It goes by the text, not by what a URL is, so an
# address that isn't one (without a scheme, or with one slash after it) is covered too.
_LOGIN = re.compile(r"^((?:[A-Za-z][A-Za-z0-9+.-]*:)?/+)?[^/?#]*@")


def _without_login(url: str) -> str:
    """The address without a user name or password before its host, as the log has it."""
    return _LOGIN.sub(r"\1", url)


def chat(model: str, prompt: str, seed: int | None, *, think: bool) -> str:
    """The model's answer to the prompt, after thinking if asked to (the thinking isn't returned); the same seed and
    prompt give the same answer."""
    url = address()
    shown = _without_login(url)
    if shown != url:
        # Before anything is asked: urllib takes them for part of the host's name, so the address never works, and
        # quotes it in what it raises. The lines below that have the address count on it having neither.
        raise OllamaError(
            "setup",
            f"Ollama at {shown} can't be asked: its address has a user name or password before the host, which can't "
            "be used (left out here)",
            advice=START_OLLAMA,
        )
    options: dict[str, int] = {"num_ctx": CONTEXT_TOKENS}
    if seed is not None:
        options["seed"] = seed
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        # Without it, Qwen3.5-9B missed the script's rules: its scripts used props it never declared. With it, a
        # one-line suggestion took 5,000 tokens (45 s on an RTX 5080), against 50 without.
        "think": think,
        "keep_alive": 0,
        "options": options,
    }
    try:
        # Inside the try, since it refuses an address that isn't a URL.
        request = urllib.request.Request(
            f"{url}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)["message"]["content"]
    except urllib.error.HTTPError as error:
        raise _refusal(url, model, error) from error
    except urllib.error.URLError as error:
        raise OllamaError("setup", f"Ollama at {url} {not_reached(error)}", advice=START_OLLAMA) from error
    except (OSError, http.client.IncompleteRead) as error:
        # It had connected: Ollama is slow, or stopped partway. Before HTTPException, since a connection closed without
        # an answer (RemoteDisconnected) is both an OSError and one.
        advice = TOO_SLOW if isinstance(error, TimeoutError) else None
        raise OllamaError("busy", f"Ollama at {url} {not_reached(error)}", advice=advice) from error
    except (ValueError, KeyError, TypeError, http.client.HTTPException) as error:
        # The address isn't one, or what answers at it doesn't speak HTTP or JSON, or not as Ollama does, so isn't it.
        said = type(error).__name__
        if not isinstance(error, http.client.HTTPException) or isinstance(error, http.client.InvalidURL):
            # Another HTTPException's text can be the answer's first line, which is the other server's words.
            said = f"{said}: {error}"
        raise OllamaError("setup", f"Ollama at {url} gave no answer to read: {said}", advice=START_OLLAMA) from error


def _refusal(url: str, model: str, error: urllib.error.HTTPError) -> OllamaError:
    """What a request answered with an HTTP error is told as. Ollama's own refusals say why in an "error" of their own,
    and go by their status. Most statuses without those words come from something else at its address (a wrong path,
    another server, a redirect, a proxy whose Ollama is down), so the address has to be corrected, or Ollama started.
    Ollama can also fail without a word, so a 500 without them is told by its code."""
    answer = error_answer(error)
    said = answer.get("error") if isinstance(answer, dict) else None
    if not isinstance(said, str):
        said = None
    if error.code == 404 and said and model in said:
        advice = f"{not_pulled(model)}. Then try again."
        return OllamaError("setup", f"Ollama refused {model}: {said}; {how_to_pull(model)}", advice=advice)
    # The status alone: what another server said is neither told nor logged.
    answered = f"Ollama at {url} {not_reached(error)}"
    if not said and error.code in PROXY_GAVE_UP:
        return OllamaError("busy", answered, advice=PROXY_WAITED)
    kind = http_kind(error.code)
    # Ollama's own 404 names the model, and it never answers this request with a 405.
    if error.code in (404, 405) or (not said and (kind != "busy" or error.code > 500)):
        return OllamaError("setup", answered, advice=START_OLLAMA)
    return OllamaError(kind, f"Ollama refused {model}: {said or f'HTTP {error.code}'}")


def not_pulled(model: str) -> str:
    """That Ollama doesn't have the model, and what to run for it to, in words for the person."""
    return f"Ollama doesn't have {model} yet; {how_to_pull(model)}"


def how_to_pull(model: str) -> str:
    """What to run for Ollama to have the model, in words for the person."""
    pull = f"ollama pull {model}"
    return f"pull it with: {pull} (or with compose.gpu.yaml: docker compose exec ollama {pull})"


def _ask_pulled() -> frozenset[str] | None:
    """The tags of the models pulled into Ollama, or None when it doesn't answer as Ollama does, or the address
    redirects: a redirect is followed here, but not by a step's POST, so the address has to be the one that answers.
    An address with a user name or password before the host is no answer either: it isn't asked, here or by a step."""
    where = address()
    if _without_login(where) != where:
        return None
    url = f"{where}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=LIST_SECONDS) as response:
            tags = frozenset(model["name"] for model in json.load(response)["models"])
            return tags if response.url == url else None
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None


class PulledModels:
    """The models Ollama has, as it last said, for listing and choosing models. Calls don't go by it: they have their
    own errors, and what was heard may be a few seconds old.

    ask: asks Ollama; clock: tells how old its answer is; wait: how long to wait for it, in seconds (None: until it
    comes)."""

    def __init__(
        self,
        ask: Callable[[], frozenset[str] | None] = _ask_pulled,
        clock: Callable[[], float] = time.monotonic,
        wait: float | None = LIST_SECONDS,
    ) -> None:
        self._ask = ask
        self._clock = clock
        self._wait = wait
        self._lock = threading.Lock()
        self._asked_at = -math.inf
        self._tags: frozenset[str] | None = None

    def tags(self) -> frozenset[str] | None:
        """The tags of the models pulled into Ollama, or None when it isn't answering."""
        # Held while asking, so requests that come together wait for one answer rather than each ask.
        with self._lock:
            if self._clock() - self._asked_at >= KEPT_SECONDS:
                self._tags = self._ask_in_time()
                self._asked_at = self._clock()
            return self._tags

    def _ask_in_time(self) -> frozenset[str] | None:
        """What Ollama says, or None when it hasn't within the wait."""
        answers: list[frozenset[str] | None] = []
        # In a thread, since a request's timeout doesn't cover looking up the host's name.
        asking = threading.Thread(target=lambda: answers.append(self._ask()), name="ollama-models", daemon=True)
        asking.start()
        asking.join(self._wait)
        return answers[0] if answers else None


_PULLED = PulledModels()


def pulled() -> frozenset[str] | None:
    """The tags of the models pulled into Ollama, as it said within the last KEPT_SECONDS; None when it isn't
    answering."""
    return _PULLED.tags()
