"""The HTTP API: a thin layer over Pipeline, with runs queued as jobs for workers (server/production/worker.py).

Served by uvicorn (see compose.yaml and docs/api.md):

    uvicorn --factory server.api.app:app_from_settings --port 8000
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from server.api.deps import LoggedIn
from server.api.routes import route_modules
from server.auth.users import AuthenticationError, PasswordChangeRequiredError, UserStore
from server.clients.base_client import ClientNotFoundError
from server.logs import configure_logging
from server.production.jobs import JobFinishedError, JobQueue, ProjectBusyError
from server.production.pipeline import Pipeline, StepNotReadyError
from server.production.steps.base_step import StepError
from server.production.store import ConcurrentEditError
from server.production.workflow import workflow_files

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
    for error_class, status_code in ERROR_STATUS.items():
        app.add_exception_handler(error_class, _error_response(status_code))
    # Everything needs a user with their own password, except the routes of a module that sets PUBLIC (logging in).
    for module in route_modules():
        app.include_router(module.router, dependencies=[] if getattr(module, "PUBLIC", False) else [LoggedIn])
    return app


def app_from_settings() -> FastAPI:
    """The app uvicorn serves: logging set up from the settings, and the database and media folder from them.

    On the first start it also creates the "mythra" user and logs its generated password. A workflow file that can't
    run stops it from starting, saying why (server/production/workflow.py).
    """
    configure_logging()
    workflow_files()
    app = create_app()
    app.state.users.ensure_admin()
    return app


def _error_response(status_code: int):
    def handle(request: Request, error: Exception) -> JSONResponse:
        # A KeyError or IndexError is a bug, not a missing project or take: let it be a 500.
        if isinstance(error, (KeyError, IndexError)):
            raise error
        return JSONResponse({"detail": str(error)}, status_code=status_code)

    return handle
