"""What routes get injected: the app's pipeline, job queue and users, the check that a project isn't busy, and the
logged-in user (required on every route but logging in, see create_app)."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from server.auth.users import AuthenticationError, PasswordChangeRequiredError, User, UserStore
from server.production.jobs import JobQueue
from server.production.pipeline import Pipeline


def get_pipeline(request: Request) -> Pipeline:
    return request.app.state.pipeline


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


def get_users(request: Request) -> UserStore:
    return request.app.state.users


PipelineDep = Annotated[Pipeline, Depends(get_pipeline)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
UsersDep = Annotated[UserStore, Depends(get_users)]


def require_idle(project_id: str, queue: QueueDep) -> None:
    """Refuse edits while one of the project's jobs runs: its save would fail and its paid output would be lost."""
    queue.ensure_idle(project_id)


# Add to the dependencies of every route that changes a project's state.
Idle = Depends(require_idle)

# Not auto_error: a missing token is an AuthenticationError (401) like a wrong one, not FastAPI's 403.
_bearer = HTTPBearer(auto_error=False)


def get_token(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]) -> str:
    """The session token from `Authorization: Bearer <token>`."""
    if credentials is None:
        raise AuthenticationError("Not logged in")
    return credentials.credentials


TokenDep = Annotated[str, Depends(get_token)]


def get_current_user(token: TokenDep, users: UsersDep) -> User:
    return users.user_for_token(token)


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require_active_user(user: CurrentUserDep) -> User:
    """A logged-in user who chose their own password; a generated one only lets them change it (under /auth)."""
    if user.must_change_password:
        raise PasswordChangeRequiredError(f"{user.username} has to change their password first")
    return user


# Added to every router but /auth in create_app, so a new route can't be left open by mistake.
LoggedIn = Depends(require_active_user)
