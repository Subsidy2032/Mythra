"""Providers' API keys as clients see them: which platforms take one, where a key comes from, and how to check one.

A platform's shared base client says that it takes a key, and what to call its provider on the settings page:

    class KlingClient(BaseClient[InputT, OutputT], platform="kling", api_key=ApiKey("Kling")): ...

The keys themselves are set on the settings page and kept in the database, encrypted (server/deployment/keys.py).
Clients don't read the database: each process gives BaseClient a KeySource when it starts (the API and the worker), and
a client asks it for its platform's key whenever it calls the provider, so a key changed on the page is used from the
next call on.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ApiKey:
    """That a platform takes an API key. provider: its provider's name, as the person knows it; note: what kind of key,
    where the provider has several, or what it needs to be allowed."""

    provider: str
    note: str = ""


class KeySource(Protocol):
    def key_for(self, platform: str) -> str | None:
        """The platform's key; None when none is set. Raises UnreadableApiKeyError for one that's set but can't be
        read."""
        ...


class NoKeys:
    """No platform has a key: the source before a process gives one, and in tests that don't."""

    def key_for(self, platform: str) -> str | None:
        return None


class StaticKeys:
    """Keys given by platform, for tests and scripts."""

    def __init__(self, keys: Mapping[str, str]) -> None:
        self._keys = dict(keys)

    def key_for(self, platform: str) -> str | None:
        return self._keys.get(platform)


class KeyCheck(ABC):
    """A platform's clients can check a key with a call to its provider that makes nothing and costs nothing, so a
    typo is found when the key is entered rather than when a step runs."""

    @classmethod
    @abstractmethod
    def check_key(cls, key: str) -> str | None:
        """Returns when the provider takes the key, with something to say about it (what it isn't allowed to do, say)
        or None; raises its ProviderError otherwise (kind setup for a key it refuses)."""


class UnreadableApiKeyError(RuntimeError):
    """A platform's key is set but can't be read: it was encrypted with another secret key file."""
