"""Keeps the views of sets and stagings that were drawn (server/production/render.py), and draws only a few at a time.

A scene's page shows a view of every staged shot, and asks for them all each time it's opened. Drawing one takes the
processor for a moment, so without this a long scene's views were drawn again on every visit, all at once, and every
other request waited behind them.

    views = DrawnViews()
    views.get(("shot", set_json, staging_json), draw)    # draws it the first time, then has it
"""

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

# How much is kept, in bytes of PNG: some hundreds of large views, or thousands of small ones.
KEPT_BYTES = 64 * 1024 * 1024
# How many are drawn at a time, which leaves the processor to other requests.
AT_ONCE = 3


class DrawnViews:
    """Views as PNGs by all they're drawn from, so one is never shown for another and nothing has to be forgotten when
    a set or staging changes. The ones unused for longest go first."""

    def __init__(self, kept_bytes: int = KEPT_BYTES, at_once: int = AT_ONCE) -> None:
        self._kept_bytes = kept_bytes
        self._drawing = threading.Semaphore(at_once)
        self._lock = threading.Lock()
        self._views: OrderedDict[str, bytes] = OrderedDict()
        self._bytes = 0

    def get(self, made_of: Any, draw: Callable[[], bytes]) -> bytes:
        """The view made of made_of (JSON-serializable: everything that decides how it looks), drawn if it isn't
        kept."""
        key = hashlib.sha256(json.dumps(made_of, sort_keys=True).encode()).hexdigest()
        view = self._kept(key)
        if view is not None:
            return view
        with self._drawing:
            # Another request may have drawn it while this one waited.
            view = self._kept(key)
            if view is None:
                view = draw()
                self._keep(key, view)
        return view

    def _kept(self, key: str) -> bytes | None:
        with self._lock:
            view = self._views.get(key)
            if view is not None:
                self._views.move_to_end(key)
            return view

    def _keep(self, key: str, view: bytes) -> None:
        with self._lock:
            self._bytes += len(view) - len(self._views.pop(key, b""))
            self._views[key] = view
            while self._bytes > self._kept_bytes:
                _, dropped = self._views.popitem(last=False)
                self._bytes -= len(dropped)
