"""What routes get injected: the app's pipeline, job queue and users, the checks that an edit can be saved beside what
the project's jobs are generating, and the logged-in user (required on every route but logging in, see create_app)."""

from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from server.auth.users import AuthenticationError, PasswordChangeRequiredError, User, UserStore
from server.production.jobs import JobQueue
from server.production.models import AssetKind
from server.production.pipeline import Pipeline
from server.production.target import Action, Target


def get_pipeline(request: Request) -> Pipeline:
    return request.app.state.pipeline


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


def get_users(request: Request) -> UserStore:
    return request.app.state.users


PipelineDep = Annotated[Pipeline, Depends(get_pipeline)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
UsersDep = Annotated[UserStore, Depends(get_users)]


def require_editable(project_id: str, queue: QueueDep) -> None:
    """Refuse edits while the script step runs in the project (see JobQueue.ensure_editable)."""
    queue.ensure_editable(project_id)


def require_output_free(
    project_id: str, scene: int, step: str, queue: QueueDep, shot: str | None = None, effect: str | None = None
) -> None:
    """Also refuse an edit of a scene's output (its takes, selection, seed or settings) while it's being generated."""
    output = Action(step, Target(scene=scene, shot=shot, effect=effect))
    queue.ensure_editable(project_id, lambda action: action == output)


def require_asset_free(
    project_id: str, kind: AssetKind, asset_id: str, queue: QueueDep, image: str | None = None
) -> None:
    """Also refuse an edit of a reference image (?image= for an extra one) while it's being generated."""
    target = Target.for_asset(kind, asset_id, image)
    queue.ensure_editable(project_id, lambda action: action.target == target)


def require_project_output_free(project_id: str, step: str, queue: QueueDep) -> None:
    """Also refuse an edit of one of the project's own outputs (the whole film's) while it's being generated."""
    output = Action(step, Target.for_project())
    queue.ensure_editable(project_id, lambda action: action == output)


def require_scene_free(project_id: str, scene: int, queue: QueueDep) -> None:
    """Also refuse deleting a scene while one of its outputs is being generated, or the whole film, which reads its
    video."""
    queue.ensure_editable(project_id, lambda action: action.target.scene == scene or action.target.is_project)


def require_project_free(project_id: str, queue: QueueDep) -> None:
    """Also refuse deleting a project while anything in it is being generated."""
    queue.ensure_editable(project_id, lambda action: True)


def require_extra_image_free(project_id: str, kind: AssetKind, asset_id: str, image_id: str, queue: QueueDep) -> None:
    """Also refuse deleting an extra reference image while it's being generated."""
    require_asset_free(project_id, kind, asset_id, queue, image_id)


def _entry_free(kind: AssetKind, param: str) -> Any:
    """Also refuse deleting a bible entry (its ID in the path parameter param) while one of its reference images is
    being generated."""

    def require_entry_free(project_id: str, request: Request, queue: QueueDep) -> None:
        entry = (kind, request.path_params[param])
        queue.ensure_editable(project_id, lambda action: (action.target.asset_kind, action.target.asset_id) == entry)

    return Depends(require_entry_free)


# One of these is in the dependencies of every route that changes a project's state: Editable, or for one that changes
# or deletes outputs, the check for them, which includes it.
Editable = Depends(require_editable)
OutputFree = Depends(require_output_free)
ProjectOutputFree = Depends(require_project_output_free)
AssetFree = Depends(require_asset_free)
SceneFree = Depends(require_scene_free)
ProjectFree = Depends(require_project_free)
ExtraImageFree = Depends(require_extra_image_free)
CharacterFree = _entry_free("character", "character_id")
LocationFree = _entry_free("location", "location_id")
PropFree = _entry_free("prop", "prop_id")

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
