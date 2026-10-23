"""Runs queued for workers (server/production/worker.py), saved in PostgreSQL.

A project's jobs run one at a time, in the order they were queued: any run can save the project (the
script step adds characters and locations), so two runs in one project would conflict. Different
projects run in parallel. A worker claims a job by locking its row, so no two workers run the same job.

While a job runs, a worker updates its heartbeat. A running job whose heartbeat is too old belongs to a
worker that stopped; it's marked failed, not queued again, so paid work isn't repeated without asking.
"""

import dataclasses
import logging
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import exists, func, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, sessionmaker

from server.db.tables import CharacterRow, JobRow, LocationRow, ProjectRow, PropRow, SceneRow
from server.logs import log_event
from server.production.models import AssetKind, Record
from server.production.pipeline import STEPS_BY_NAME, Action
from server.production.steps.reference_image_step import must_match_message
from server.production.store import ProjectNotFoundError, SceneNotFoundError

logger = logging.getLogger(__name__)

JobKind = Literal["run", "redo", "run_all", "generate_asset"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
FINISHED: tuple[JobStatus, ...] = ("succeeded", "failed", "cancelled")

# Workers update the heartbeat this often; a running job with a heartbeat older than STALE_AFTER is failed.
HEARTBEAT_SECONDS = 30
STALE_AFTER = timedelta(minutes=5)
# Times a claim is retried when another worker claims a job of the same project at the same moment.
CLAIM_ATTEMPTS = 3


class JobNotFoundError(LookupError):
    pass


class JobFinishedError(Exception):
    """The job already finished, so it can't be cancelled."""


class ProjectBusyError(Exception):
    """The project has a running job, so it can't be edited until the job finishes."""


class Job(Record):
    id: int
    project_id: str
    # None for bible asset jobs.
    scene: int | None
    kind: JobKind
    step: str | None
    shot: str | None
    effect: str | None
    asset_kind: AssetKind | None
    asset_id: str | None
    # One of the asset's extra images; None for its main image.
    asset_image: str | None = None
    status: JobStatus
    cancel_requested: bool
    # Each finished target: its step and target fields, such as {"step": "video", "scene": 1, "shot": "s1"}.
    progress: list[dict]
    # The target a running job is working on, the same way; None between targets and once it's finished.
    current: dict | None = None
    error: str | None
    worker: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None


class JobQueue:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    # Queuing

    def enqueue_run(
        self,
        project_id: str,
        scene: int,
        kind: Literal["run", "redo", "run_all"],
        *,
        step: str | None = None,
        shot: str | None = None,
        effect: str | None = None,
    ) -> Job:
        """Queue a run of one step (all its targets, one shot or one effect), or of everything that can run.

        Only the arguments' shape is checked; whether the shot exists is up to the scene's script when the job runs.
        """
        if kind == "run_all":
            if step is not None or shot is not None or effect is not None:
                raise ValueError("run_all runs every step, so it takes no step, shot or effect")
        else:
            _check_target_args(step, shot, effect)
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            if session.get(SceneRow, (project_id, scene)) is None:
                raise SceneNotFoundError(f"Project {project_id!r} has no scene {scene}")
            row = JobRow(project_id=project_id, scene_number=scene, kind=kind, step=step, shot=shot, effect=effect)
            return self._add(session, row)

    def enqueue_asset(self, project_id: str, kind: AssetKind, asset_id: str, image: str | None = None) -> Job:
        """Queue a new reference image take for a character, location or prop: its main image, or an extra one."""
        table = {"character": CharacterRow, "location": LocationRow, "prop": PropRow}.get(kind)
        if table is None:
            raise ValueError(f"Unknown asset kind {kind!r}; it's character, location or prop")
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            row = session.get(table, (project_id, asset_id))
            if row is None:
                raise ValueError(f"No {kind} {asset_id!r} in the bible")
            if kind == "prop" and row.must_match:
                # Refused now: the run would fail anyway, and mark an uploaded image as failed.
                raise ValueError(must_match_message(row.name))
            if image is not None and image not in {extra["id"] for extra in row.extra_images}:
                raise ValueError(f"{row.name} has no image {image!r}")
            row = JobRow(project_id=project_id, kind="generate_asset", step="reference_image", asset_kind=kind,
                         asset_id=asset_id, asset_image=image)
            return self._add(session, row)

    # Reading

    def get(self, job_id: int) -> Job:
        with self.sessions() as session:
            row = session.get(JobRow, job_id)
            if row is None:
                raise JobNotFoundError(f"No job {job_id}")
            return _job(row)

    def for_project(self, project_id: str, statuses: Collection[JobStatus] = ()) -> list[Job]:
        """A project's jobs, oldest first: those in one of statuses, or every one without any."""
        with self.sessions() as session:
            query = select(JobRow).where(JobRow.project_id == project_id).order_by(JobRow.id)
            if statuses:
                query = query.where(JobRow.status.in_(statuses))
            return [_job(row) for row in session.scalars(query)]

    def running_job(self, project_id: str) -> int | None:
        with self.sessions() as session:
            query = select(JobRow.id).where(JobRow.project_id == project_id, JobRow.status == "running")
            return session.scalar(query)

    def ensure_idle(self, project_id: str) -> None:
        """Raise ProjectBusyError if a job is running in the project, since saving an edit would make it fail."""
        job_id = self.running_job(project_id)
        if job_id is not None:
            raise ProjectBusyError(
                f"Project {project_id!r} is busy running job {job_id}; wait for it to finish or cancel it"
            )

    # Cancelling

    def request_cancel(self, job_id: int) -> Job:
        """Cancel a queued job, or ask a running one to stop after the target it's working on."""
        with self.sessions.begin() as session:
            row = session.get(JobRow, job_id, with_for_update=True)
            if row is None:
                raise JobNotFoundError(f"No job {job_id}")
            if row.status in FINISHED:
                raise JobFinishedError(f"Job {job_id} already finished ({row.status})")
            if row.status == "queued":
                row.status, row.finished_at = "cancelled", func.now()
            else:
                row.cancel_requested = True
            session.flush()
            session.refresh(row)
            job = _job(row)
        log_event(logger, logging.INFO, "job cancel requested", job=job_id, project=job.project_id, status=job.status)
        return job

    # Working, for workers

    def claim(self, worker: str) -> Job | None:
        """Start the oldest job that can run now (none earlier in its project is queued or running), or None."""
        self.mark_stale()
        earlier = aliased(JobRow)
        waiting = exists().where(
            earlier.project_id == JobRow.project_id,
            earlier.status.in_(("queued", "running")),
            earlier.id < JobRow.id,
        )
        query = (
            select(JobRow)
            .where(JobRow.status == "queued", ~waiting)
            .order_by(JobRow.id)
            .limit(1)
            .with_for_update(skip_locked=True, of=JobRow)
        )
        for _ in range(CLAIM_ATTEMPTS):
            try:
                with self.sessions.begin() as session:
                    row = session.scalars(query).first()
                    if row is None:
                        return None
                    row.status, row.worker = "running", worker
                    row.started_at = row.heartbeat_at = func.now()
                    session.flush()
                    session.refresh(row)
                    return _job(row)
            except IntegrityError:
                # Another worker started a job of the same project at the same moment.
                continue
        return None

    def heartbeat(self, job_id: int) -> None:
        with self.sessions.begin() as session:
            session.execute(
                update(JobRow).where(JobRow.id == job_id, JobRow.status == "running").values(heartbeat_at=func.now())
            )

    def start_target(self, job_id: int, action: Action) -> None:
        """Record the target the job is starting on as its current one."""
        with self.sessions.begin() as session:
            session.execute(update(JobRow).where(JobRow.id == job_id).values(current=_action_fields(action)))

    def add_progress(self, job_id: int, action: Action) -> None:
        """Record a target the job finished; it has none current until it starts the next."""
        appended = JobRow.progress.op("||")(literal([_action_fields(action)], JSONB))
        with self.sessions.begin() as session:
            session.execute(update(JobRow).where(JobRow.id == job_id).values(progress=appended, current=None))

    def finish(self, job_id: int, status: JobStatus, error: str | None = None) -> None:
        if status not in FINISHED:
            raise ValueError(f"A job can't finish as {status!r}")
        with self.sessions.begin() as session:
            session.execute(
                update(JobRow)
                .where(JobRow.id == job_id)
                .values(status=status, error=error, finished_at=func.now(), current=None)
            )

    def mark_stale(self, now: datetime | None = None, max_age: timedelta = STALE_AFTER) -> list[int]:
        """Fail running jobs whose worker stopped updating their heartbeat; returns their IDs."""
        cutoff = (func.now() if now is None else now) - max_age
        with self.sessions.begin() as session:
            stale = session.execute(
                update(JobRow)
                .where(JobRow.status == "running", JobRow.heartbeat_at < cutoff)
                .values(
                    status="failed", error="The worker running this job stopped", finished_at=func.now(), current=None
                )
                .returning(JobRow.id, JobRow.project_id, JobRow.worker)
            ).all()
        for job_id, project_id, worker in stale:
            log_event(logger, logging.WARNING, "stale job failed", job=job_id, project=project_id, worker=worker)
        return [job_id for job_id, _, _ in stale]

    def _add(self, session: Session, row: JobRow) -> Job:
        session.add(row)
        session.flush()
        session.refresh(row)
        job = _job(row)
        log_event(logger, logging.INFO, "job queued", job=job.id, project=job.project_id, scene=job.scene,
                  kind=job.kind, step=job.step, shot=job.shot, effect=job.effect, asset=job.asset_id)
        return job


def _check_target_args(step_name: str | None, shot: str | None, effect: str | None) -> None:
    if step_name is None:
        raise ValueError("A step is needed")
    step = STEPS_BY_NAME.get(step_name)
    if step is None:
        raise ValueError(f"Unknown step {step_name!r}; steps are {', '.join(STEPS_BY_NAME)}")
    if step.SCOPE == "asset":
        raise ValueError(f"{step_name} is for bible assets; queue an asset job")
    if effect is not None and step.SCOPE != "effect":
        raise ValueError(f"{step_name} isn't per sound effect")
    if effect is not None and shot is None:
        raise ValueError("An effect needs its shot")
    if shot is not None and step.SCOPE == "scene":
        raise ValueError(f"{step_name} isn't per shot")


def _action_fields(action: Action) -> dict:
    """An action's step and the fields of its target that are set, as jobs store them."""
    return {"step": action.step, **{k: v for k, v in dataclasses.asdict(action.target).items() if v is not None}}


def _require_project(session: Session, project_id: str) -> None:
    if session.get(ProjectRow, project_id) is None:
        raise ProjectNotFoundError(f"No project {project_id!r}")


def _job(row: JobRow) -> Job:
    # Validated from a dict, which turns the stored strings into their Literal types.
    return Job.model_validate(dict(
        id=row.id,
        project_id=row.project_id,
        scene=row.scene_number,
        kind=row.kind,
        step=row.step,
        shot=row.shot,
        effect=row.effect,
        asset_kind=row.asset_kind,
        asset_id=row.asset_id,
        asset_image=row.asset_image,
        status=row.status,
        cancel_requested=row.cancel_requested,
        progress=row.progress,
        current=row.current,
        error=row.error,
        worker=row.worker,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        heartbeat_at=row.heartbeat_at,
    ))
