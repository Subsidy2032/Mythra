"""Providers' API keys, as set on the settings page: kept in the database, encrypted with the deployment's secret key
(server/deployment/secret.py), and never given back whole (the page shows the last few characters).

Nothing is cached, so the API and every worker use a key from the call after it's changed, without restarting.

    keys = ApiKeyStore(sessions)
    BaseClient.use_key_source(keys)    # clients ask it for their platform's key (server/clients/api_keys.py)
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from server.clients.api_keys import ApiKey, UnreadableApiKeyError
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.errors import ProviderError
from server.config import get_settings
from server.db.tables import ApiKeyRow, UserRow
from server.deployment.secret import read_secret_key
from server.logs import log_event
from server.production.failures import KeyCheckResult, key_check

logger = logging.getLogger(__name__)

# How many of a key's last characters the page shows, and the shortest key that shows them: a shorter one would be
# mostly given away.
HINT_CHARS = 4
MIN_HINTED_CHARS = 9
# The longest key taken: providers' keys are well under it, so more is something else pasted.
MAX_API_KEY_CHARS = 1000


class UnknownKeyPlatformError(LookupError):
    """No client of the platform takes an API key."""


@dataclass(frozen=True)
class StoredKey:
    """A key as the settings page shows it: never the key itself."""

    platform: str
    # Whether it can be decrypted with the current secret key file.
    readable: bool
    # Its last characters; None for a short key.
    hint: str | None
    updated_at: datetime
    # The username of who set it; None when that user is gone.
    updated_by: str | None


class ApiKeyStore:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        secret: Fernet | None = None,
        *,
        secret_file: Path | None = None,
        media_dir: Path | None = None,
    ) -> None:
        self.sessions = sessions
        self._given_secret = secret
        self._secret_file = secret_file
        self._media_dir = media_dir

    @cached_property
    def _secret(self) -> Fernet:
        """The secret key, read from its file the first time it's needed."""
        if self._given_secret is not None:
            return self._given_secret
        settings = get_settings()
        return read_secret_key(
            self._secret_file or settings.mythra_secret_key_file, self._media_dir or settings.mythra_media_dir
        )

    def check(self) -> None:
        """Raises SecretKeyError when the secret key file can't be used, so a process stops at start rather than when
        a key is first needed."""
        _ = self._secret

    def key_for(self, platform: str) -> str | None:
        """The platform's key; None when none is set. Raises UnreadableApiKeyError for one the secret key file
        doesn't decrypt."""
        with self.sessions() as session:
            ciphertext = session.scalar(select(ApiKeyRow.ciphertext).where(ApiKeyRow.platform == platform))
        return None if ciphertext is None else self._decrypt(platform, ciphertext)

    def keys(self) -> dict[str, StoredKey]:
        """Every key that's set, by platform."""
        with self.sessions() as session:
            rows = session.execute(
                select(ApiKeyRow, UserRow.username).outerjoin(UserRow, UserRow.id == ApiKeyRow.updated_by)
            ).all()
        return {
            row.platform: StoredKey(row.platform, self._readable(row), row.hint, row.updated_at, username)
            for row, username in rows
        }

    def status(self) -> dict[str, bool]:
        """Whether each platform's key can be read, for the platforms that have one."""
        return {platform: key.readable for platform, key in self.keys().items()}

    def set(self, platform: str, key: str, *, user_id: int | None = None) -> StoredKey:
        """Set the platform's key, replacing the one before."""
        _taking_keys(platform)
        key = key.strip()
        if not key:
            raise ValueError("The key is empty")
        if any(character.isspace() for character in key):
            raise ValueError("The key has a space or a line break in it; paste the key alone")
        hint = key[-HINT_CHARS:] if len(key) >= MIN_HINTED_CHARS else None
        ciphertext = self._secret.encrypt(key.encode()).decode()
        values = {"ciphertext": ciphertext, "hint": hint, "updated_by": user_id}
        with self.sessions.begin() as session:
            session.execute(
                insert(ApiKeyRow)
                .values(platform=platform, **values)
                .on_conflict_do_update(index_elements=[ApiKeyRow.platform], set_={**values, "updated_at": func.now()})
            )
        log_event(logger, logging.INFO, "api key set", platform=platform, user_id=user_id)
        return self.keys()[platform]

    def delete(self, platform: str, *, user_id: int | None = None) -> None:
        """Remove the platform's key, so its models can't run until another is set."""
        _taking_keys(platform)
        with self.sessions.begin() as session:
            session.execute(delete(ApiKeyRow).where(ApiKeyRow.platform == platform))
        log_event(logger, logging.INFO, "api key removed", platform=platform, user_id=user_id)

    def test(self, platform: str, key: str | None = None) -> KeyCheckResult:
        """Ask the platform's provider whether it takes key, or the saved key when none is given. Nothing is made or
        paid for, so nothing is recorded in the costs; what the provider said goes to the log, never the key."""
        declared = _taking_keys(platform)
        check = BaseClient.key_check(platform)
        if check is None:
            raise ValueError(f"{declared.provider}'s key can't be checked from Mythra")
        if key is None:
            try:
                key = self.key_for(platform)
            except UnreadableApiKeyError as error:
                raise ValueError(MissingApiKeyError(declared.provider, str(error), "unreadable").message) from error
            if key is None:
                raise ValueError(f"No key is set for {declared.provider}")
        key = key.strip()
        if not key:
            raise ValueError("The key is empty")
        refusal: ProviderError | None = None
        note: str | None = None
        try:
            note = check(key)
        except ProviderError as refused:
            refusal = refused
        result = key_check(declared.provider, refusal, note)
        log_event(
            logger, logging.WARNING if result.ref else logging.INFO, "api key checked", platform=platform,
            works=result.works, kind=refusal and refusal.kind, error=refusal and str(refusal), ref=result.ref,
        )
        return result

    def _readable(self, row: ApiKeyRow) -> bool:
        try:
            self._decrypt(row.platform, row.ciphertext)
        except UnreadableApiKeyError:
            return False
        return True

    def _decrypt(self, platform: str, ciphertext: str) -> str:
        try:
            return self._secret.decrypt(ciphertext.encode()).decode()
        except InvalidToken:
            raise UnreadableApiKeyError(f"{platform}'s API key was encrypted with another secret key file") from None


def _taking_keys(platform: str) -> ApiKey:
    """What the platform's clients say of its key; UnknownKeyPlatformError when none takes one."""
    declared = BaseClient.key_platforms().get(platform)
    if declared is None:
        raise UnknownKeyPlatformError(f"No {platform} client takes an API key")
    return declared
