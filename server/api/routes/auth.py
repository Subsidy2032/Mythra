"""Logging in and out, and changing the password. The client keeps the token and sends it as a Bearer token."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, TokenDep, UsersDep
from server.api.schemas import LoginRequest, PasswordChange
from server.auth.users import Login, User

router = APIRouter(prefix="/auth", tags=["auth"])
# Included without a login, since logging in is how a user gets a session; /me, /password and /logout check theirs.
PUBLIC = True


@router.post("/login")
def login(body: LoginRequest, users: UsersDep) -> Login:
    """A new session. If the user's must_change_password is set, the client asks for a new password first."""
    return users.login(body.username, body.password)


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
