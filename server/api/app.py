"""The HTTP API: a thin layer over Pipeline, with runs queued as jobs for workers (server/production/worker.py).

Served by uvicorn (see compose.yaml and docs/api.md):

    uvicorn --factory server.api.app:app_from_settings --port 8000
"""

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from server.api.deps import LoggedIn
from server.api.routes import route_modules
from server.auth.users import AuthenticationError, PasswordChangeRequiredError, UserStore
from server.clients.base_client import BaseClient, ClientNotFoundError
from server.clients.errors import ProviderError
from server.logs import configure_logging, log_event
from server.production import failures
from server.production.jobs import JobFinishedError, JobQueue, ProjectBusyError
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
}


def create_app(
    pipeline: Pipeline | None = None, queue: JobQueue | None = None, users: UserStore | None = None
) -> FastAPI:
    """The API app, by default on the database and media folder from the settings."""
    app = FastAPI(title="Mythra")
    app.state.pipeline = pipeline or Pipeline()
    app.state.queue = queue or JobQueue(app.state.pipeline.store.sessions)
    app.state.users = users or UserStore(app.state.pipeline.store.sessions)
    # Clients get their providers' keys from the ones set on the settings page.
    BaseClient.use_key_source(app.state.pipeline.keys)
    for error_class, status_code in ERROR_STATUS.items():
        app.add_exception_handler(error_class, _error_response(status_code))
    app.add_exception_handler(ProviderError, _provider_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    # Everything needs a user with their own password, except the routes of a module that sets PUBLIC (logging in).
    for module in route_modules():
        app.include_router(module.router, dependencies=[] if getattr(module, "PUBLIC", False) else [LoggedIn])
    return app


def app_from_settings() -> FastAPI:
    """The app uvicorn serves: logging set up from the settings, and the database and media folder from them.

    On the first start it also creates the "mythra" user and logs its generated password. A workflow file that can't
    run, or a secret key file that can't be read, stops it from starting, saying why (server/production/workflow.py,
    server/deployment/secret.py).
    """
    configure_logging()
    workflow_files()
    app = create_app()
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


def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    """A request whose values the API doesn't take: 422, with each problem as detail, as FastAPI gives it, and a
    reference to its log line. The client checks what it sends, so one is a bug in it, or a page opened before the API
    changed (outdated: it sent a field the API doesn't know, or left out one it needs)."""
    assert isinstance(error, RequestValidationError)
    problems = jsonable_encoder(error.errors())
    outdated = any(problem.get("type") in ("extra_forbidden", "missing") for problem in problems)
    ref = failures.new_reference()
    # What was sent can be a password: the log gets where each problem is and what it is, not the value.
    said = "; ".join(f"{'.'.join(map(str, problem.get('loc', ())))}: {problem.get('msg')}" for problem in problems)
    log_event(logger, logging.WARNING, "request refused", path=request.url.path, error=said, ref=ref, outdated=outdated)
    return JSONResponse({"detail": problems, "ref": ref, "outdated": outdated}, status_code=422)
