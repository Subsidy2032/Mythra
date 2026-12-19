"""Logging in and out, changing the password, and starting as a guest of a public demo. The client keeps the token
and sends it as a Bearer token."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request

from server.api.deps import CurrentUserDep, DemoDep, TokenDep, UsersDep
from server.api.schemas import GuestRequest, LoginRequest, PasswordChange
from server.auth.users import Login, User
from server.deployment.demo import start_guest

router = APIRouter(prefix="/auth", tags=["auth"])
# Included without a login, since logging in is how a user gets a session; /me, /password and /logout check theirs.
PUBLIC = True


@router.post("/login")
def login(body: LoginRequest, users: UsersDep) -> Login:
    """A new session. If the user's must_change_password is set, the client asks for a new password first."""
    return users.login(body.username, body.password)


@router.post("/guest", status_code=201)
def guest(body: GuestRequest, users: UsersDep, demo: DemoDep, request: Request) -> Login:
    """A new guest of a public demo, logged in until their time is up (their user's expires_at), when they're deleted
    with everything they made. address: the visitor's, as the client saw it, for how many guests it may start. 404
    when this isn't a demo; 503 when the demo is full, 429 when the address started too many."""
    if demo is None:
        raise LookupError("This isn't a demo")
    return start_guest(users, demo, request.app.state.guest_throttle, body.address, datetime.now(UTC))


@router.get("/me")
def me(user: CurrentUserDep) -> User:
    return user


@router.post("/password")
def change_password(body: PasswordChange, token: TokenDep, users: UsersDep) -> User:
    """Set a new password; the user's other sessions end, and this one stays logged in."""
    return users.change_password(token, body.current_password, body.new_password)


@router.post("/logout", status_code=204)
def logout(token: TokenDep, users: UsersDep) -> None:
    users.logout(token)
