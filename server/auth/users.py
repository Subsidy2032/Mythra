"""Users and their logins, saved in PostgreSQL.

Passwords are hashed with scrypt. A login is a random token that the client keeps in a cookie and sends as
`Authorization: Bearer <token>`; only its SHA-256 is stored. The first user, "mythra", is created with a
generated password when the API starts (ensure_admin), and has to choose a new one after logging in.

A public demo (docs/demo.md) also has guests: users made by "Try the demo", with no password anyone is given, whose
session lasts until they expire, when they're deleted with everything they made (server/deployment/demo.py).
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta
from functools import cache

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from server.config import get_settings
from server.db.engine import make_engine, make_session_factory
from server.db.tables import ChargeRow, SessionRow, UserRow
from server.logs import log_event
from server.production.models import Record

logger = logging.getLogger(__name__)

ADMIN_USERNAME = "mythra"
# A guest's username is this followed by random hex.
GUEST_PREFIX = "guest-"
MIN_PASSWORD_LENGTH = 12
SESSION_LIFETIME = timedelta(days=14)

# scrypt cost: about 16 MB and a few tens of milliseconds per hash.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
SCRYPT_MAX_MEMORY = 64 * 1024 * 1024


class AuthenticationError(Exception):
    """Wrong username or password, or a missing, unknown or expired session."""


class PasswordChangeRequiredError(Exception):
    """The user logged in with a generated password, so they have to choose a new one before anything else."""


class User(Record):
    id: int
    username: str
    must_change_password: bool
    # When a guest of a public demo is deleted with everything they made; None for every other user.
    expires_at: datetime | None = None

    @property
    def guest(self) -> bool:
        return self.expires_at is not None


class Login(Record):
    token: str
    user: User


def hash_password(password: str) -> str:
    """`scrypt$<n>$<r>$<p>$<salt>$<hash>`, with the salt and hash in hex; the parameters are kept so they can change."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p)), bytes.fromhex(digest))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAX_MEMORY, dklen=32)


@cache
def _unknown_user_hash() -> str:
    """Checked against when the username doesn't exist, so a login takes as long either way."""
    return hash_password(secrets.token_urlsafe(16))


def generate_password() -> str:
    return secrets.token_urlsafe(18)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user(row: UserRow) -> User:
    return User(id=row.id, username=row.username, must_change_password=row.must_change_password,
                expires_at=row.expires_at)


def _check_new_password(new_password: str, current_password: str) -> None:
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"The new password must be at least {MIN_PASSWORD_LENGTH} characters")
    if new_password == current_password:
        raise ValueError("The new password must be different from the current one")


class UserStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    @classmethod
    def from_settings(cls) -> "UserStore":
        return cls(make_session_factory(make_engine(get_settings().database_url())))

    def ensure_admin(self) -> str | None:
        """Create the "mythra" user if it doesn't exist; returns its generated password, which is also logged.

        Safe when several API processes start at once: only the one whose insert succeeds logs a password.
        """
        password = generate_password()
        statement = (
            insert(UserRow)
            .values(username=ADMIN_USERNAME, password_hash=hash_password(password), must_change_password=True)
            .on_conflict_do_nothing(index_elements=[UserRow.username])
            .returning(UserRow.id)
        )
        with self.sessions.begin() as session:
            if session.scalar(statement) is None:
                return None
        log_event(logger, logging.WARNING, "created the first user; log in to the client and change its password",
                  username=ADMIN_USERNAME, password=password)
        return password

    def create_user(self, username: str, password: str, *, must_change_password: bool = False) -> User:
        with self.sessions.begin() as session:
            if session.scalar(select(UserRow.id).where(UserRow.username == username)) is not None:
                raise ValueError(f"User {username!r} already exists")
            row = UserRow(username=username, password_hash=hash_password(password),
                          must_change_password=must_change_password)
            session.add(row)
            session.flush()
            return _user(row)

    def create_guest(self, expires_at: datetime) -> Login:
        """A new guest, logged in until expires_at, when they're deleted. Their password is random and given to no
        one, so the session is the only way in."""
        with self.sessions.begin() as session:
            row = UserRow(username=GUEST_PREFIX + secrets.token_hex(6),
                          password_hash=hash_password(secrets.token_urlsafe(32)), expires_at=expires_at)
            session.add(row)
            session.flush()
            token = secrets.token_urlsafe(32)
            session.add(SessionRow(token_hash=_token_hash(token), user_id=row.id, expires_at=expires_at))
            return Login(token=token, user=_user(row))

    def count_guests(self, now: datetime) -> int:
        """How many guests haven't expired yet."""
        with self.sessions() as session:
            return session.scalar(select(func.count()).select_from(UserRow).where(UserRow.expires_at > now)) or 0

    def expired_guests(self, now: datetime) -> list[User]:
        """The guests whose time is up, the longest gone first."""
        with self.sessions() as session:
            rows = session.scalars(select(UserRow).where(UserRow.expires_at <= now).order_by(UserRow.expires_at))
            return [_user(row) for row in rows]

    def delete_guest(self, user_id: int) -> None:
        """Delete a guest with their sessions and the record of their model calls, which would otherwise outlive them
        (charges keep a deleted user's). Their projects have to be deleted first, with their media files."""
        with self.sessions.begin() as session:
            row = session.get(UserRow, user_id)
            if row is None or row.expires_at is None:
                raise ValueError(f"User {user_id} isn't a guest")
            session.execute(delete(ChargeRow).where(ChargeRow.user_id == user_id))
            session.delete(row)
        log_event(logger, logging.INFO, "guest deleted", username=row.username)

    def login(self, username: str, password: str) -> Login:
        with self.sessions.begin() as session:
            row = session.scalar(select(UserRow).where(UserRow.username == username))
            stored = row.password_hash if row is not None else _unknown_user_hash()
            if not verify_password(password, stored) or row is None:
                raise AuthenticationError("Wrong username or password")
            session.execute(delete(SessionRow).where(SessionRow.user_id == row.id,
                                                     SessionRow.expires_at <= func.now()))
            token = secrets.token_urlsafe(32)
            session.add(SessionRow(token_hash=_token_hash(token), user_id=row.id,
                                   expires_at=func.now() + SESSION_LIFETIME))
            return Login(token=token, user=_user(row))

    def user_for_token(self, token: str) -> User:
        with self.sessions() as session:
            return _user(self._row_for_token(session, token))

    def logout(self, token: str) -> None:
        with self.sessions.begin() as session:
            session.execute(delete(SessionRow).where(SessionRow.token_hash == _token_hash(token)))

    def change_password(self, token: str, current_password: str, new_password: str) -> User:
        """Set a new password and end the user's other sessions; the one changing it stays logged in."""
        with self.sessions.begin() as session:
            row = self._row_for_token(session, token)
            if not verify_password(current_password, row.password_hash):
                raise AuthenticationError("The current password is wrong")
            _check_new_password(new_password, current_password)
            session.execute(
                update(UserRow)
                .where(UserRow.id == row.id)
                .values(password_hash=hash_password(new_password), must_change_password=False)
            )
            session.execute(delete(SessionRow).where(SessionRow.user_id == row.id,
                                                     SessionRow.token_hash != _token_hash(token)))
            session.refresh(row)
            return _user(row)

    @staticmethod
    def _row_for_token(session: Session, token: str) -> UserRow:
        row = session.scalar(
            select(UserRow)
            .join(SessionRow, SessionRow.user_id == UserRow.id)
            .where(SessionRow.token_hash == _token_hash(token), SessionRow.expires_at > func.now())
        )
        if row is None:
            raise AuthenticationError("Not logged in, or the session expired")
        return row
