"""Queuing runs for workers, following them, and cancelling them."""

from typing import Annotated

from fastapi import APIRouter, Query

from server.api.deps import CurrentUserDep, JobId, PipelineDep, QueueDep, SceneNumber
from server.api.schemas import RunRequest
from server.production.jobs import Job, JobStatus
from server.production.store import ProjectNotFoundError

router = APIRouter(tags=["jobs"])


@router.post("/projects/{project_id}/scenes/{scene}/jobs", status_code=202)
def queue_run(
    project_id: str, scene: SceneNumber, body: RunRequest, pipeline: PipelineDep, queue: QueueDep, user: CurrentUserDep
) -> Job:
    """Queue a run; poll GET /jobs/{id} until it finishes. A project's jobs run side by side, but what a job makes
    waits while an earlier one may still remake what it's made from."""
    if body.remake is not None:
        # Loads the project, so a refusal says what its workflow calls a scene (see names.py).
        pipeline.workflow(project_id)
    return queue.enqueue_run(project_id, scene, body.action, step=body.step, shot=body.shot, effect=body.effect,
                             without_picture=body.without_picture, remake=body.remake, user_id=user.id)


@router.get("/projects/{project_id}/jobs")
def project_jobs(
    project_id: str, pipeline: PipelineDep, queue: QueueDep, status: Annotated[list[JobStatus] | None, Query()] = None
) -> list[Job]:
    """The project's jobs, oldest first; ?status= (repeated for several) keeps those in one of the statuses, such as
    ?status=queued&status=running for the ones not finished."""
    if not pipeline.store.project_exists(project_id):
        raise ProjectNotFoundError(f"No project {project_id!r}")
    return queue.for_project(project_id, status or ())


@router.get("/jobs/{job_id}")
def get_job(job_id: JobId, queue: QueueDep) -> Job:
    return queue.get(job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: JobId, queue: QueueDep) -> Job:
    """Cancel a queued job, or stop a running one after the target it's working on (a model call can't be stopped)."""
    return queue.request_cancel(job_id)
