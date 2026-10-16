"""What routes get injected: the app's pipeline and job queue, and the check that a project isn't busy."""

from typing import Annotated

from fastapi import Depends, Request

from server.production.jobs import JobQueue
from server.production.pipeline import Pipeline


def get_pipeline(request: Request) -> Pipeline:
    return request.app.state.pipeline


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


PipelineDep = Annotated[Pipeline, Depends(get_pipeline)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]


def require_idle(project_id: str, queue: QueueDep) -> None:
    """Refuse edits while one of the project's jobs runs: its save would fail and its paid output would be lost."""
    queue.ensure_idle(project_id)


# Add to the dependencies of every route that changes a project's state.
Idle = Depends(require_idle)
