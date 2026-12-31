"""What routes get injected: the app's pipeline, job queue and users, the checks that an edit can be saved beside what
the project's jobs are generating, the logged-in user (required on every route but logging in, see create_app), the
project a path names, read as an ID a project can have before anything asks the database for it, the check that every
text a request sends is text the database can hold, the check that the project isn't in the trash, and in a public
demo, the checks that a guest reaches only their own projects and stays within what they may use."""

import re
from collections.abc import Iterable, Iterator
from typing import Annotated, Any

from fastapi import Depends, Request, params
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, TypeAdapter, ValidationError

from server.auth.users import AuthenticationError, PasswordChangeRequiredError, User, UserStore
from server.deployment.demo import Demo, DemoLimitError
from server.production.jobs import JobNotFoundError, JobQueue
from server.production.models import AssetKind, Id
from server.production.pipeline import Pipeline
from server.production.store import ProjectNotFoundError
from server.production.target import Action, Target


def get_pipeline(request: Request) -> Pipeline:
    return request.app.state.pipeline


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


def get_users(request: Request) -> UserStore:
    return request.app.state.users


def get_demo(request: Request) -> Demo | None:
    """What a guest may use, when this is a public demo; None otherwise."""
    return request.app.state.demo


PipelineDep = Annotated[Pipeline, Depends(get_pipeline)]
DemoDep = Annotated[Demo | None, Depends(get_demo)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
UsersDep = Annotated[UserStore, Depends(get_users)]

# A scene's number as a path gives it, or ?scene= on a location's set view: a whole number from 1, where a project
# starts counting its scenes, to the largest that scenes.number can hold (a 32-bit integer). Every route that reads a
# scene's number takes it as this type, and so do the checks below that read it, so the limit is in one place. A number
# past the limit fails in the database rather than finding no scene, so it's refused before the database is asked. A
# guest's needs no reading of its own, as a job's does (JobId): require_own_project goes by the path's project_id, and
# answers before the scene is read.
SceneNumber = Annotated[int, Field(ge=1, le=2**31 - 1)]


def require_editable(project_id: str, queue: QueueDep) -> None:
    """Refuse edits while the script step runs in the project (see JobQueue.ensure_editable)."""
    queue.ensure_editable(project_id)


def require_output_free(
    project_id: str, scene: SceneNumber, step: str, queue: QueueDep, shot: str | None = None, effect: str | None = None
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


def require_staging_free(project_id: str, scene: SceneNumber, queue: QueueDep) -> None:
    """Also refuse an edit of a scene's staging while it's being generated."""
    output = Action("staging", Target.for_scene(scene))
    queue.ensure_editable(project_id, lambda action: action == output)


def require_project_output_free(project_id: str, step: str, queue: QueueDep) -> None:
    """Also refuse an edit of one of the project's own outputs (the whole film's) while it's being generated."""
    output = Action(step, Target.for_project())
    queue.ensure_editable(project_id, lambda action: action == output)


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
# or deletes outputs, the check for them, which includes it. Only deleting a scene or a project has none: it checks as
# it moves the one or the other to the trash, so nothing starts in between (put_scene and put_project in
# server/production/trash.py).
Editable = Depends(require_editable)
OutputFree = Depends(require_output_free)
ProjectOutputFree = Depends(require_project_output_free)
AssetFree = Depends(require_asset_free)
StagingFree = Depends(require_staging_free)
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

ActiveUserDep = Annotated[User, Depends(require_active_user)]


# A project's ID as a path gives it. Every project's ID is an Id (Project.id: a-z, 0-9, "_" and "-", 64 characters at
# most), whether the API made it from the title or an account chose it, so text that isn't one is no project's, and
# it's answered as a project that isn't there before the database is asked. Some of it the database can't be asked
# for at all: a NUL fails there rather than find no project. It's a 404 and not the 422 a scene's number or a job's
# gets (SceneNumber, JobId): those are text that has to read as a number, while any text is a project's ID or isn't,
# and a 404 is what a client already takes for a project that isn't there. It's the same for a guest, who is told
# that of every project but their own.
_project_id = TypeAdapter(Id)


def project_in_path(request: Request) -> str | None:
    """The ID of the project a route's path names, by its project_id; None for a path that names none. Text that
    isn't an ID is ProjectNotFoundError, worded as the store words a project that isn't there."""
    written = request.path_params.get("project_id")
    if written is None:
        return None
    try:
        return _project_id.validate_python(written)
    except ValidationError:
        raise ProjectNotFoundError(f"No project {written!r}") from None


# Added to every router that isn't public in create_app, between LoggedIn and OwnProject: before any check or route
# asks the database for the project, and for every user, where OwnProject is a guest's.
PossibleProject = Depends(project_in_path)


def ensure_own_project(user: User, project_id: str, pipeline: Pipeline) -> None:
    """A guest reaches only the projects they created: anyone else's is ProjectNotFoundError, as if it didn't exist,
    so a guest can't tell another guest's project is there. Other users reach every project."""
    if user.guest and pipeline.store.project_owner(project_id) != user.id:
        raise ProjectNotFoundError(f"No project {project_id!r}")


# A job's number as a path gives it: a whole number from 1, as the database counts jobs, to the largest that jobs.id
# can hold (a 32-bit integer). The jobs routes take their job_id as this type, and require_own_project reads a guest's
# with it, so the limit is in one place and the check can't read a number otherwise than the routes do. A number past
# the limit fails in the database rather than finding no job, so it's refused before the database is asked.
JobId = Annotated[int, Field(ge=1, le=2**31 - 1)]
# FastAPI has pydantic read the path's text as the route's type; this reads the same text the same way.
_job_id = TypeAdapter(JobId)


def require_own_project(request: Request, user: ActiveUserDep, pipeline: PipelineDep, queue: QueueDep) -> None:
    """The project a route's path names, by its project_id or the project of its job_id, is one the user may reach
    (ensure_own_project). A job of a project they may not reach is JobNotFoundError, as if the job didn't exist, so the
    answer doesn't name its project. So is a job_id that isn't a job's number (JobId), which the route refuses for other
    users (422): a guest is told the same of everything that isn't a job of theirs. A route that names a project
    elsewhere (in its body) checks it itself. The project_id is read as PossibleProject reads it, so this check asks
    the database for nothing that one wouldn't, wherever it stands among the checks."""
    if not user.guest:
        return
    project_id = project_in_path(request)
    job_id = request.path_params.get("job_id")
    if project_id is not None:
        ensure_own_project(user, project_id, pipeline)
    elif job_id is not None:
        try:
            # Read as the route reads it, so that "12.0", which is job 12 to the route, is checked as job 12.
            number = _job_id.validate_python(job_id)
        except ValidationError:
            # Not a job's number ("abc", or one no job can have: 0, or past what the database holds), so no job. It
            # isn't left to the route to refuse, as it does for other users: this check then wouldn't hold for a
            # job_id the route could read and this couldn't. The 404 tells a guest nothing.
            raise JobNotFoundError(f"No job {job_id}") from None
        job = queue.get(number)
        try:
            ensure_own_project(user, job.project_id, pipeline)
        except ProjectNotFoundError:
            # Worded as JobQueue.get words a job that isn't there.
            raise JobNotFoundError(f"No job {job.id}") from None


# Added to every router but /auth in create_app, beside LoggedIn.
OwnProject = Depends(require_own_project)


# Text the database can't hold, wherever it would be saved or looked up: a NUL, and half of a surrogate pair, which
# isn't a character (JSON can write one alone, as "\ud800"). PostgreSQL takes neither in text or in JSON, so text with
# one fails there rather than be saved or find nothing.
_UNSTORABLE = re.compile(r"[\x00\ud800-\udfff]")
UNSTORABLE_TEXT = "Text can't have a NUL or half of a surrogate pair in it"
# Where in a request such text is: the names and positions that lead to it, as FastAPI's problems say where ("loc").
Place = tuple[str | int, ...]
# Stands for a name that has it itself (a mapping's key, a query's name), as pydantic marks a key; the name isn't
# repeated.
KEY = "[key]"


def unstorable_place(value: Any) -> Place | None:
    """Where a value read from JSON has text the database can't hold: the first such text in it, in the order it was
    sent, down through its lists and mappings, a mapping's names before what's under them; None when it has none. It
    keeps the lists and mappings it's inside of itself rather than call itself for each, since json reads a body
    nested deeper than Python's calls can be. And it looks at each part as it comes to it rather than set them all
    aside first, which took a long list several times as long."""
    # Each list or mapping it's inside of, the outermost first: where that one is, and those of its parts not looked
    # at yet, by name or position. The value itself stands as the one part of a list, which the answer leaves out.
    inside: list[tuple[Any, Iterator[tuple[str | int, Any]]]] = [(None, iter(enumerate((value,))))]
    while inside:
        at, parts = inside[-1]
        for name, part in parts:
            if isinstance(part, str):
                if _UNSTORABLE.search(part):
                    return _written_out((at, name))[1:]
            elif isinstance(part, dict):
                if any(map(_UNSTORABLE.search, part)):
                    return _written_out(((at, name), KEY))[1:]
                inside.append(((at, name), iter(part.items())))
                break
            elif isinstance(part, list):
                inside.append(((at, name), iter(enumerate(part))))
                break
        else:
            inside.pop()
    return None


def _written_out(at: Any) -> Place:
    """A place as unstorable_place keeps it while it looks (the last name with the place before it, back to None)."""
    names = []
    while at is not None:
        at, name = at
        names.append(name)
    return tuple(reversed(names))


def _unstorable_among(where: str, named: Iterable[tuple[str, Any]]) -> Place | None:
    """The same among what a request sends by name: a path's parameters, a query's, a form's fields (a file isn't
    text)."""
    for name, text in named:
        if _UNSTORABLE.search(name):
            return (where, KEY)
        if isinstance(text, str) and _UNSTORABLE.search(text):
            return (where, name)
    return None


async def _unstorable_in_body(request: Request) -> Place | None:
    """The same in the body of a route that takes one: a form's fields, or JSON. FastAPI has read it by now, and the
    request keeps what was read (the form with its files where they were put, unread; the JSON), so nothing is read
    twice; a route that takes no body reads none."""
    field = request.scope["route"].body_field
    if field is None:
        return None
    # How FastAPI itself tells a route that reads a form (get_request_handler in fastapi/routing.py). The route is the
    # module's own, as its router declared it: the checks create_app adds read no body, so its body is the request's.
    if isinstance(field.field_info, params.Form):
        return _unstorable_among("body", (await request.form()).multi_items())
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        # No JSON that can be read. FastAPI reads a body as JSON only when it's sent as JSON, and gives the route
        # anything else as it came, which the route refuses: such a body is read here for the first time, and one
        # that isn't JSON either, or nothing at all, is left to the route.
        return None
    place = unstorable_place(body)
    return None if place is None else ("body", *place)


async def require_storable_text(request: Request) -> None:
    """Every text a request sends is text the database can hold: its path's parameters, its query and its body, a
    mapping's keys too. One that isn't is refused as a value the API doesn't take (422, see _invalid_request in
    server/api/app.py), saying where the first is and not what it is, before the route or its own checks read any of
    it. A password is held to it as well, though it's only hashed: the rule is every text's."""
    place = (
        _unstorable_among("path", request.path_params.items())
        or _unstorable_among("query", request.query_params.multi_items())
        or await _unstorable_in_body(request)
    )
    if place is not None:
        raise RequestValidationError([{"type": "text_not_storable", "loc": place, "msg": UNSTORABLE_TEXT}])


# Added to every router in create_app, /auth's too. It comes after the checks above where there are any: who asks is
# answered first, a project's ID with a NUL is a project that isn't there (PossibleProject), and a guest is told of a
# project or a job that isn't theirs before anything else. None of those asks the database for a request's text.
StorableText = Depends(require_storable_text)


def require_project_there(request: Request, pipeline: PipelineDep, queue: QueueDep) -> None:
    """The project a route's path names, by its project_id or the project of its job_id, is there: one in the trash is
    answered as one that never was, before the route or a check of its own reads anything. So is a job of it, as a job
    that isn't there. What isn't a job's number is left to the route, which refuses it (422), and a route that names a
    project elsewhere (in its body) sees to it itself."""
    project_id = project_in_path(request)
    job_id = request.path_params.get("job_id")
    if project_id is not None:
        if not pipeline.store.project_exists(project_id):
            raise ProjectNotFoundError(f"No project {project_id!r}")
    elif job_id is not None:
        try:
            job = queue.get(_job_id.validate_python(job_id))
        except ValidationError:
            return
        if not pipeline.store.project_exists(job.project_id):
            # Worded as JobQueue.get words a job that isn't there.
            raise JobNotFoundError(f"No job {job.id}")


# Added to every router that isn't public in create_app, but for the trash's own, whose routes are for the projects in
# it (REACHES_TRASH). Last, since it asks the database for what the request names.
ProjectThere = Depends(require_project_there)


def require_project_room(user: ActiveUserDep, pipeline: PipelineDep, demo: DemoDep) -> None:
    """A guest keeps at most the demo's max_projects at once."""
    if demo is not None and user.guest and len(pipeline.store.project_ids(owner_id=user.id)) >= demo.max_projects:
        raise DemoLimitError(f"A guest can keep {demo.max_projects} projects at once in this demo. Delete one first.")


def require_scene_room(project_id: str, user: ActiveUserDep, pipeline: PipelineDep, demo: DemoDep) -> None:
    """A guest's project has at most the demo's max_scenes."""
    if demo is not None and user.guest and len(pipeline.store.scene_numbers(project_id)) >= demo.max_scenes:
        raise DemoLimitError(f"A project can have {demo.max_scenes} scenes in this demo. Delete one first.")


def require_upload_room(project_id: str, user: ActiveUserDep, pipeline: PipelineDep, demo: DemoDep) -> None:
    """A guest's upload is refused once their project's media files take the demo's max_project_mb. Each file is
    already limited by its kind (a graphic to 10 MB, a track to 30 MB, a take to 150 MB), so a project goes over by one
    file at most."""
    if demo is not None and user.guest and pipeline.store.media.folder_bytes(project_id) >= demo.max_project_bytes:
        raise DemoLimitError(
            f"This project's files take the {demo.max_project_mb} MB a project can have in this demo. Delete some "
            "uploads, or start another project."
        )


# In the dependencies of POST /projects, of adding a scene, and of every route that takes an upload or crops a take
# (which adds a file without a model, so a guest's crops count too).
ProjectRoom = Depends(require_project_room)
SceneRoom = Depends(require_scene_room)
UploadRoom = Depends(require_upload_room)
