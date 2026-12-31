"""The HTTP API: a thin layer over Pipeline, with runs queued as jobs for workers (server/production/worker.py).

Served by uvicorn (see compose.yaml and docs/api.md):

    uvicorn --factory server.api.app:app_from_settings --port 8000
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from server.api.deps import LoggedIn, OwnProject, PossibleProject, ProjectThere, StorableText
from server.api.routes import route_modules
from server.auth.users import AuthenticationError, PasswordChangeRequiredError, UserStore
from server.clients.base_client import BaseClient, ClientNotFoundError
from server.clients.errors import ProviderError
from server.config import get_settings
from server.deployment.demo import (
    DEMO_PLATFORMS,
    NOT_IN_DEMO,
    Demo,
    DemoFullError,
    GuestThrottle,
    TooManyGuestsError,
    load_demo,
)
from server.logs import configure_logging, log_event
from server.production import failures
from server.production.jobs import JobFinishedError, JobQueue, ProjectBusyError, SceneRunGoesOnError
from server.production.pipeline import Pipeline, StepNotReadyError
from server.production.steps.base_step import StepError
from server.production.store import ConcurrentEditError
from server.production.workflow import workflow_files

logger = logging.getLogger(__name__)

# HTTP status for each error the pipeline raises. Handlers are matched by class hierarchy, so a
# subclass listed here (ClientNotFoundError is a LookupError) wins over its base class.
ERROR_STATUS: dict[type[Exception], int] = {
    ClientNotFoundError: 400,
    AuthenticationError: 401,
    PasswordChangeRequiredError: 403,
    LookupError: 404,
    ValueError: 400,
    StepError: 409,
    StepNotReadyError: 409,
    ConcurrentEditError: 409,
    ProjectBusyError: 409,
    JobFinishedError: 409,
    SceneRunGoesOnError: 409,
    TooManyGuestsError: 429,
    DemoFullError: 503,
}


def create_app(
    pipeline: Pipeline | None = None,
    queue: JobQueue | None = None,
    users: UserStore | None = None,
    demo: Demo | None = None,
) -> FastAPI:
    """The API app, by default on the database and media folder from the settings; with demo, a public demo's (see
    server/deployment/demo.py), which runs only the mock models and leaves out the settings."""
    app = FastAPI(title="Mythra")
    app.state.pipeline = pipeline or Pipeline()
    app.state.queue = queue or JobQueue(app.state.pipeline.store.sessions)
    app.state.users = users or UserStore(app.state.pipeline.store.sessions)
    app.state.demo = demo
    app.state.guest_throttle = GuestThrottle(demo.guests_per_address_per_hour) if demo else None
    # Clients get their providers' keys from the ones set on the settings page.
    BaseClient.use_key_source(app.state.pipeline.keys)
    BaseClient.use_platforms(DEMO_PLATFORMS if demo else None, NOT_IN_DEMO)
    for error_class, status_code in ERROR_STATUS.items():
        app.add_exception_handler(error_class, _error_response(status_code))
    app.add_exception_handler(ProviderError, _provider_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    for module in route_modules():
        # A demo leaves out what's whoever runs Mythra's: the settings, and the media files of every project.
        if demo is not None and getattr(module, "DEPLOYMENT_ONLY", False):
            continue
        # Everything needs a user with their own password, a path whose project, if it names one, has an ID a project
        # can have, and a user who may reach that project, in that order: except the routes of a module that sets
        # PUBLIC (logging in, and what a visitor needs to know before it). Then every route, a public one too, needs
        # text the database can hold, before it reads anything else of the request. Last, the project has to be there,
        # and not in the trash, except for the routes of the trash itself (REACHES_TRASH).
        public = getattr(module, "PUBLIC", False)
        checks = [] if public else [LoggedIn, PossibleProject, OwnProject]
        there = [] if public or getattr(module, "REACHES_TRASH", False) else [ProjectThere]
        app.include_router(module.router, dependencies=[*checks, StorableText, *there])
    return app


def app_from_settings() -> FastAPI:
    """The app uvicorn serves: logging set up from the settings, and the database and media folder from them.

    On the first start it also creates the "mythra" user and logs its generated password. A workflow file that can't
    run, a secret key file that can't be read, or in a demo (MYTHRA_DEMO) an invalid server/demo.toml, stops it from
    starting, saying why (server/production/workflow.py, server/deployment/secret.py, server/deployment/demo.py).
    """
    configure_logging()
    workflow_files()
    # A demo whose file is invalid stops it from starting too.
    app = create_app(demo=load_demo() if get_settings().mythra_demo else None)
    # A secret key file that can't be read stops it from starting, saying why, rather than when a key is first needed.
    app.state.pipeline.keys.check()
    app.state.users.ensure_admin()
    return app


def _error_response(status_code: int):
    def handle(request: Request, error: Exception) -> JSONResponse:
        # A KeyError or IndexError is a bug, not a missing project or take: let it be a 500.
        if isinstance(error, (KeyError, IndexError)):
            raise error
        return JSONResponse({"detail": str(error)}, status_code=status_code)

    return handle


def _provider_error(request: Request, error: Exception) -> JSONResponse:
    """A provider that couldn't make what a request asked for (a suggestion, a voice's sample, its list of voices):
    502, with what the person is told as detail, and the kind of problem (see server/clients/errors.py)."""
    assert isinstance(error, ProviderError)
    failure = failures.failure_of(error)
    log_event(logger, logging.WARNING if failure.expected else logging.ERROR, "provider failed",
              path=request.url.path, kind=error.kind, error=failure.detail, ref=failure.ref)
    return JSONResponse({"detail": failure.message, "kind": error.kind, "ref": failure.ref}, status_code=502)


# How much of a refused request its answer and its log line say, whatever was sent: a request can have as many
# problems as it has fields, a name in it can be as long as the request, and text the database can't hold is placed by
# every list it's inside of. The first problems, the first parts of where each is, the first characters of a name
# there (or of the problem's kind) and of the words that say what's wrong. They're the answer's shape, said in
# docs/api.md, not something a deployment sets, and each is well past what a request the client sends is refused
# with: a handful of problems, a place 8 parts deep, an ID's 64 characters, a sentence.
LISTED_PROBLEMS = 10
PLACE_PARTS = 20
NAME_CHARACTERS = 100
WORDS_CHARACTERS = 500


def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    """A request whose values the API doesn't take: 422, with its first problems as detail (_problems: the kind of
    each, where it is and what's wrong with it, without the value beside it), how many more it has (more), and a
    reference to its log line. The client checks what it sends, so one is a bug in it, or a page opened before the
    API changed (outdated: it sent a field the API doesn't know, or left out one it needs, in any of its problems,
    listed or not). Text the database can't hold is one too (require_storable_text in server/api/deps.py), which says
    where the first such text is."""
    assert isinstance(error, RequestValidationError)
    found = error.errors()
    problems = _problems(error)
    more = len(found) - len(problems)
    # Of every problem, not only those listed: a field the API doesn't know is said after the fields it does.
    outdated = any(problem.get("type") in ("extra_forbidden", "missing") for problem in found)
    ref = failures.new_reference()
    # The log line says of each listed problem what the answer does: where it is and what's wrong, without the value;
    # then how many more there are.
    said = "; ".join(f"{'.'.join(map(str, problem['loc']))}: {problem['msg']}" for problem in problems)
    if more:
        said += f"; and {more} more"
    log_event(logger, logging.WARNING, "request refused", path=request.url.path, error=said, ref=ref, outdated=outdated)
    return JSONResponse({"detail": problems, "more": more, "ref": ref, "outdated": outdated}, status_code=422)


def _problems(error: RequestValidationError) -> list[dict[str, Any]]:
    """What the answer and the log line say of each problem of a refused request: its kind (type), where it is (loc:
    the part of the request, then the names and positions that lead to the value) and what's wrong with it, in words
    (msg), as FastAPI has them. FastAPI's own answer also repeats the value (input) and what it was held to (ctx,
    which msg mostly says in words; of JSON that can't be read it had the reader's reason, which goes with it); this
    one repeats neither. What was sent can be a password, and it can be as long as the request, or an uploaded file's
    insides. It can also be something JSON can't write (a body that isn't text, a NaN, lists inside each other deeper
    than Python's calls go), and the refusal would then fail as it's answered: a 400 in Python's own words, or a 500,
    where the request was only wrong. So nothing here is read from what was sent: a problem is the text and whole
    numbers that FastAPI, pydantic or one of the API's own checks made it with. The words are theirs, and where a
    rule of the API's own words a problem with a name that was sent (a set's sign, by its name), that name is in
    them. Only the first LISTED_PROBLEMS are written, in the order they were made, and each is cut to what an answer
    has room for (_place, _cut)."""
    return [
        {
            "type": _cut(str(problem.get("type", "")), NAME_CHARACTERS),
            "loc": _place(tuple(problem.get("loc", ()))),
            "msg": _cut(str(problem.get("msg", "")), WORDS_CHARACTERS),
        }
        for problem in error.errors()[:LISTED_PROBLEMS]
    ]


def _place(place: tuple[Any, ...]) -> list[str | int]:
    """Where a problem is, as an answer has room for it: its first PLACE_PARTS parts, a position as the whole number
    it is and a name cut like any text (_cut), and then, if it had more, how many more as a last part ("[4981 more]").
    So a place of more parts than PLACE_PARTS is a cut one. Its start says which of the request's fields it's under;
    what's left out is how deep the request went on below."""
    parts: list[str | int] = [
        part if isinstance(part, int) else _cut(str(part), NAME_CHARACTERS) for part in place[:PLACE_PARTS]
    ]
    if len(place) > PLACE_PARTS:
        parts.append(f"[{len(place) - PLACE_PARTS} more]")
    return parts


def _cut(text: str, longest: int) -> str:
    """Text as an answer has room for it and can carry it (_writable): whole when it has at most longest characters,
    or else its first longest and then how many more it had ("[999900 more]"), counted as they were sent. So a name
    longer than NAME_CHARACTERS is a cut one. It's cut before it's made writable, so half of a surrogate pair is cut
    as the one character it was sent as, and never through its escape."""
    if len(text) > longest:
        text = f"{text[:longest]}[{len(text) - longest} more]"
    return _writable(text)


def _writable(text: str) -> str:
    """Text as an answer can carry it. Half of a surrogate pair isn't a character and can't be sent, so one is written
    out as its escape (the six characters \\ud800). pydantic's own problems have none, since it reads a name with
    one as U+FFFD; this is for a problem made anywhere else."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")
