"""The GPU models a process has loaded, one at a time, so they leave memory for each other (and for other processes).

Each local model's weights take 6 to 25 GB of RAM while loaded, so a worker that kept every model it had used would
run out of memory. Using a model through the pool unloads any other model first, and a model left unused for
IDLE_SECONDS is unloaded too, which lets a process that only made a suggestion (the API) give its memory back.
One generation runs at a time per process: the GPU has room for one. Across processes, jobs keep to one
through the local-gpu limit in server/model_limits.toml.

    with LOCAL_MODELS.use(("qwen-image", repo), lambda: load(repo)) as pipeline:
        pipeline(...)

Kokoro (speech) isn't here: it's small and runs on the CPU.
"""

import ctypes
import gc
import logging
import sys
import threading
import time
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager, suppress
from typing import Any

from server.logs import log_event

logger = logging.getLogger(__name__)

# How long a model stays loaded after its last use. A scene's run uses each model for a stretch (all keyframes,
# then all sound effects), so the pool rarely reloads within one.
IDLE_SECONDS = 600.0


class LocalModels:
    """At most one loaded model, used by one caller at a time, unloaded when another is needed or after idling."""

    def __init__(self, idle_seconds: float = IDLE_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self.idle_seconds = idle_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._key: Hashable | None = None
        self._model: Any = None
        self._last_used = 0.0
        self._timer: threading.Timer | None = None

    @property
    def loaded(self) -> Hashable | None:
        """The key of the loaded model, or None."""
        return self._key

    @contextmanager
    def use(self, key: Hashable, load: Callable[[], Any]) -> Iterator[Any]:
        """The model for key, loaded with load() after unloading any other; others wait until this use ends."""
        with self._lock:
            if self._key != key:
                self._unload(f"to make room for {key}")
                started = self._clock()
                self._model = load()
                self._key = key
                log_event(logger, logging.INFO, "local model loaded", model=str(key),
                          seconds=round(self._clock() - started, 1))
            try:
                yield self._model
            finally:
                self._last_used = self._clock()
                self._schedule_idle_unload()

    def unload_idle(self) -> bool:
        """Unload the model if it's gone unused for idle_seconds; whether it did. A use in progress is waited for."""
        with self._lock:
            if self._key is None or self._clock() - self._last_used < self.idle_seconds:
                return False
            self._unload(f"unused for {self.idle_seconds:.0f}s")
            return True

    def unload(self) -> None:
        """Unload the model now, once any use in progress ends."""
        with self._lock:
            self._unload("asked to")

    def _unload(self, reason: str) -> None:
        if self._key is None:
            return
        key, model = self._key, self._model
        self._key, self._model = None, None
        _free(model)
        del model
        gc.collect()
        _empty_gpu_cache()
        _return_freed_memory()
        log_event(logger, logging.INFO, "local model unloaded", model=str(key), reason=reason)

    def _schedule_idle_unload(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        # A little after the deadline, so the check finds the model idle long enough.
        self._timer = threading.Timer(self.idle_seconds + 1, self.unload_idle)
        self._timer.daemon = True
        self._timer.start()


def _free(model: Any) -> None:
    """Drop what keeps a model's weights alive besides the pool's reference: a diffusers pipeline's offload hooks
    hold its components."""
    remove_hooks = getattr(model, "remove_all_hooks", None)
    if callable(remove_hooks):
        remove_hooks()


def _return_freed_memory() -> None:
    """Have glibc give freed memory back to the system. Without it, an unloaded model's 8 GB stayed with the process
    (Qwen-Image: 9.9 GB resident after unloading, 2.3 GB after this), though nothing referred to it any more."""
    # Not glibc (macOS, musl): nothing to do.
    with suppress(OSError, AttributeError):
        ctypes.CDLL("libc.so.6").malloc_trim(0)


def _empty_gpu_cache() -> None:
    """Give the GPU memory torch keeps cached back to the driver, when torch is loaded (it's the optional extra)."""
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available():
        torch.cuda.empty_cache()


# The process's pool, shared by every local GPU model.
LOCAL_MODELS = LocalModels()
