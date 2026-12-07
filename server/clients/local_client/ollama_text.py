"""Runs text models with Ollama, a separate service (the ollama service in compose.gpu.yaml) reached over HTTP.

Each request unloads the model when it's done (keep_alive 0), so it doesn't hold VRAM that image models need.
"""

import json
import urllib.error
import urllib.request

from server.clients.errors import ProviderError, http_kind
from server.config import get_settings

# Tokens of context: script prompts carry the project's documents, up to 60,000 characters, besides the bible.
CONTEXT_TOKENS = 32768
# Loading the model and writing a whole scene can take minutes on a busy GPU.
TIMEOUT_SECONDS = 600


class OllamaError(ProviderError):
    """Ollama couldn't be reached, or refused the request. It runs beside Mythra, so it not answering, or not having
    the model, is Mythra's setup."""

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
    request = urllib.request.Request(
        f"{url}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)["message"]["content"]
    except urllib.error.HTTPError as error:
        message = _error_text(error)
        if error.code == 404:
            message += f"; pull it with: docker compose exec ollama ollama pull {model}"
        kind = "setup" if error.code == 404 else http_kind(error.code)
        raise OllamaError(kind, f"Ollama refused {model}: {message}") from error
    except urllib.error.URLError as error:
        raise OllamaError("setup", f"Ollama isn't reachable at {url}: {error.reason}") from error


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        return json.load(error)["error"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {error.code}"
