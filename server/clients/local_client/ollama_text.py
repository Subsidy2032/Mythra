"""Runs text models with Ollama, a separate service (the ollama service in compose.gpu.yaml) reached over HTTP.

Each request unloads the model when it's done (keep_alive 0), so it doesn't hold VRAM that image models need.

Where models are listed and chosen, pulled() says which models Ollama has, as it said within the last few seconds.
"""

import http.client
import json
import math
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from server.clients.errors import ProviderError, http_kind, not_reached
from server.config import get_settings

# Tokens of context: script prompts carry the project's documents, up to 60,000 characters, besides the bible.
CONTEXT_TOKENS = 32768
# Loading the model and writing a whole scene can take minutes on a busy GPU.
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


class OllamaError(ProviderError):
    """Ollama couldn't be reached, refused the request, or stopped before it answered. It runs beside Mythra, so it not
    being there, or not having the model, is Mythra's setup, with advice on what to do about it. Once it took the
    request, being too slow or stopping partway is busy: trying again may work."""

    PROVIDER = "The local text model"


def chat(model: str, prompt: str, seed: int | None, *, think: bool) -> str:
    """The model's answer to the prompt, after thinking if asked to (the thinking isn't returned); the same seed and
    prompt give the same answer."""
    url = get_settings().mythra_ollama_url.rstrip("/")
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
        said = f"Ollama refused {model}: {_error_text(error)}"
        if error.code == 404:
            advice = f"{not_pulled(model)}. Then try again."
            raise OllamaError("setup", f"{said}; {how_to_pull(model)}", advice=advice) from error
        raise OllamaError(http_kind(error.code), said) from error
    except urllib.error.URLError as error:
        raise OllamaError("setup", f"Ollama at {url} {not_reached(error)}", advice=START_OLLAMA) from error
    except OSError as error:
        # It had connected: Ollama is slow, or stopped partway. Before HTTPException, since a connection closed without
        # an answer (RemoteDisconnected) is both.
        raise OllamaError("busy", f"Ollama at {url} {not_reached(error)}") from error
    except http.client.IncompleteRead as error:
        raise OllamaError("busy", f"Ollama at {url} stopped partway through its answer: {error}") from error
    except (ValueError, KeyError, TypeError, http.client.HTTPException) as error:
        # The address isn't one, or what answers at it doesn't speak HTTP or JSON, or not as Ollama does, so isn't it.
        said = f"{type(error).__name__}: {error}"
        raise OllamaError("setup", f"Ollama at {url} gave no answer to read: {said}", advice=START_OLLAMA) from error


def not_pulled(model: str) -> str:
    """That Ollama doesn't have the model, and what to run for it to, in words for the person."""
    return f"Ollama doesn't have {model} yet; {how_to_pull(model)}"


def how_to_pull(model: str) -> str:
    """What to run for Ollama to have the model, in words for the person."""
    pull = f"ollama pull {model}"
    return f"pull it with: {pull} (or with compose.gpu.yaml: docker compose exec ollama {pull})"


def _ask_pulled() -> frozenset[str] | None:
    """The tags of the models pulled into Ollama, or None when it doesn't answer as Ollama does."""
    url = get_settings().mythra_ollama_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=LIST_SECONDS) as response:
            return frozenset(model["name"] for model in json.load(response)["models"])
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


def _error_text(error: urllib.error.HTTPError) -> str:
    """What Ollama said was wrong, or the answer's code when it didn't say, or stopped while it did."""
    try:
        return json.load(error)["error"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return f"HTTP {error.code}"
