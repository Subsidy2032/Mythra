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
    """Ollama couldn't be reached, refused the request, or stopped before it answered, or its address isn't one that's
    asked. It runs beside Mythra, so it not being there, or not having the model, is Mythra's setup, with advice on what
    to do about it. Once it took the request, being too slow or stopping partway is busy: trying again may work. Being
    too slow has advice too, for when it doesn't."""

    PROVIDER = "The local text model"


# The only addresses that are asked: http or https, a host's name or IP address (an IPv6 one in square brackets, the %
# before its zone written %25), maybe a port in digits, and maybe a path of letters, digits, ".", "_", "~" and "-"
# between slashes. Nothing in one can be a user name, a password or a key, which people do write into an address
# (http://user:password@host, or ?key= after it): urllib takes what's before an @ for part of the host's name, turns a
# %40 in it into an @, and quotes what it can't read in what it raises, so the log had them. A password can't be told
# from a path by the text, since it can have a "/", a "?" or a "#" in it, so nothing that could be either is let
# through. It isn't a check that the address is right: urllib and the network say that of the ones asked.
# Matched with fullmatch, since $ also matches before a last line break, and without flags, since ignoring case lets
# a letter from outside ASCII through (U+017F, the long s, for the s of https).
_SCHEME = re.compile(r"[Hh][Tt][Tt][Pp][Ss]?://")
_ADDRESS = re.compile(
    _SCHEME.pattern
    + r"(?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+(?:%25[A-Za-z0-9._~-]+)?\])"
    r"(?::(?P<port>[0-9]{1,5}))?"
    r"(?:/[A-Za-z0-9._~/-]*)?"
)
# The highest port there is. Five digits can say more.
HIGHEST_PORT = 65535

# What the log says of an address that isn't asked: the first thing wrong with it, then what it has to be. Every word
# is fixed. The address isn't shown, in whole or in part, since any part of one that isn't plain may be a password.
NO_ADDRESS = "has no address in it"
HAS_AT = "has an @ in it, as one with a user name or password does, and Mythra sends neither"
NO_SCHEME = "doesn't begin with http:// or https://"
HAS_QUERY = "has a ? or a # in it, which can't be used: a request's path is added to the address's end"
NOT_PLAIN = "doesn't have just a host, a port in digits (65535 at most) and a path after the //"
ADDRESS_FORM = (
    "It has to be http:// or https://, then a host's name or IP address (an IPv6 one in square brackets), then maybe a "
    ":port and a /path of letters, digits, '.', '_', '~' and '-', and nothing else (see docs/local-models.md). It "
    "isn't shown here, since it may hold a password"
)


def address() -> str:
    """Where Ollama is (MYTHRA_OLLAMA_URL), without what a request drops from it, so it can be compared with where an
    answer came from. Only an address that's plainly one (_ADDRESS) is returned. Any other raises an OllamaError whose
    words are fixed and have nothing of the address in them. Everything that reads the setting does it here, so an
    address that isn't asked reaches neither urllib nor the log."""
    written = get_settings().mythra_ollama_url.strip()
    where = written.rstrip("/")
    found = _ADDRESS.fullmatch(where)
    if found is None or int(found["port"] or 0) > HIGHEST_PORT:
        raise OllamaError(
            "setup",
            f"Ollama can't be asked: the address in MYTHRA_OLLAMA_URL {_whats_wrong(written)}. {ADDRESS_FORM}",
            advice=START_OLLAMA,
        )
    return where


def _whats_wrong(written: str) -> str:
    """The first thing wrong with an address that isn't asked, as one of the fixed texts above."""
    if not written.strip("/"):
        return NO_ADDRESS
    if "@" in written:
        return HAS_AT
    if _SCHEME.match(written) is None:
        return NO_SCHEME
    if "?" in written or "#" in written:
        return HAS_QUERY
    return NOT_PLAIN


def chat(model: str, prompt: str, seed: int | None, *, think: bool) -> str:
    """The model's answer to the prompt, after thinking if asked to (the thinking isn't returned); the same seed and
    prompt give the same answer."""
    url = address()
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
        # Inside the try, since it refuses an address it can't read, such as square brackets around what isn't an IP
        # address.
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
        # urllib can't read the address (though address() let it through) or a proxy's, or what answers there doesn't
        # speak HTTP or JSON, or not as Ollama does, so isn't it.
        said = type(error).__name__
        if not isinstance(error, http.client.HTTPException):
            # An HTTPException's text can be the answer's first line, which is the other server's words, or quote an
            # address that isn't MYTHRA_OLLAMA_URL's and may hold a password: a proxy's, or one it was sent on to. The
            # others' words are kept, since they say what's wrong with an address that was asked, though a ValueError
            # can quote a proxy's address too (see A proxy's address that urllib can't read, in docs/backlog.md).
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
    An address that address() refuses is no answer either: it isn't asked, here or by a step."""
    try:
        # Inside the try: this runs in PulledModels' thread, where an error that nothing catches is only printed.
        url = f"{address()}/api/tags"
        with urllib.request.urlopen(url, timeout=LIST_SECONDS) as response:
            tags = frozenset(model["name"] for model in json.load(response)["models"])
            return tags if response.url == url else None
    except (OllamaError, OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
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
