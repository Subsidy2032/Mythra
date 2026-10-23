"""Runs queued jobs (server/production/jobs.py) until stopped. Run several to work on several projects at once.

    python -m server.production.worker   # Ctrl+C or SIGTERM stops it after the current job

How long it waits when no job is queued is the MYTHRA_WORKER_POLL_SECONDS setting.
"""

import logging
import os
import signal
import socket
import threading

from server.config import get_settings
from server.logs import configure_logging, log_context, log_event
from server.production.jobs import HEARTBEAT_SECONDS, Job, JobQueue
from server.production.models import AssetKind, required
from server.production.pipeline import Action, Pipeline, StepFailedError, StepNotReadyError
from server.production.target import Target

# Named explicitly: run with -m, __name__ is "__main__", which isn't under the server logger.
logger = logging.getLogger("server.production.worker")


class JobCancelled(Exception):
    """Raised between targets when someone asked for the running job to be cancelled."""


class Worker:
    def __init__(self, pipeline: Pipeline, queue: JobQueue, name: str | None = None) -> None:
        self.pipeline = pipeline
        self.queue = queue
        self.name = name or f"{socket.gethostname()}:{os.getpid()}"
        self._current: int | None = None
        self._stopping = threading.Event()

    def run_once(self) -> Job | None:
        """Claim one job and run it, returning it as it finished, or None when no job can run now."""
        job = self.queue.claim(self.name)
        if job is None:
            return None
        self._current = job.id
        try:
            with log_context(job=job.id, project=job.project_id, scene=job.scene):
                self._run(job)
        finally:
            self._current = None
        return self.queue.get(job.id)

    def run_forever(self, poll_seconds: float = 1.0) -> None:
        """Run jobs until stop() or SIGTERM/SIGINT; a second signal stops at once."""
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)
        heartbeat = threading.Thread(target=self._beat, name="heartbeat", daemon=True)
        heartbeat.start()
        log_event(logger, logging.INFO, "worker started", worker=self.name)
        try:
            while not self._stopping.is_set():
                if self.run_once() is None:
                    self._stopping.wait(poll_seconds)
        finally:
            self._stopping.set()
            heartbeat.join()
        log_event(logger, logging.INFO, "worker stopped", worker=self.name)

    def stop(self) -> None:
        self._stopping.set()

    def _run(self, job: Job) -> None:
        log_event(logger, logging.INFO, "job started", kind=job.kind, step=job.step)
        try:
            self._dispatch(job)
        except JobCancelled:
            self.queue.finish(job.id, "cancelled")
            log_event(logger, logging.INFO, "job cancelled")
        except Exception as error:
            message = str(error) or type(error).__name__
            self.queue.finish(job.id, "failed", message)
            # Problems with the project (a step that can't run, a shot that doesn't exist) need no traceback.
            expected = isinstance(error, (StepFailedError, StepNotReadyError, ValueError, LookupError))
            log_event(logger, logging.WARNING if expected else logging.ERROR, "job failed", exc_info=not expected,
                      error=message)
        else:
            self.queue.finish(job.id, "succeeded")
            log_event(logger, logging.INFO, "job finished")

    def _dispatch(self, job: Job) -> None:
        def on_start(action: Action) -> None:
            self.queue.start_target(job.id, action)

        def on_done(action: Action) -> None:
            self.queue.add_progress(job.id, action)
            if self.queue.get(job.id).cancel_requested:
                raise JobCancelled

        # The fields a job of its kind always has (JobQueue sets them).
        missing = f"{job.kind} job {job.id} has no"
        if job.kind == "run_all":
            scene = required(job.scene, f"{missing} scene")
            self.pipeline.run_all(job.project_id, scene, on_start=on_start, on_done=on_done)
        elif job.kind in ("run", "redo"):
            run = self.pipeline.run if job.kind == "run" else self.pipeline.redo
            scene, step = required(job.scene, f"{missing} scene"), required(job.step, f"{missing} step")
            run(job.project_id, scene, step, job.shot, effect=job.effect, on_start=on_start, on_done=on_done)
        elif job.kind == "generate_asset":
            kind: AssetKind = required(job.asset_kind, f"{missing} asset")
            asset_id = required(job.asset_id, f"{missing} asset")
            action = Action(required(job.step, f"{missing} step"), Target.for_asset(kind, asset_id, job.asset_image))
            on_start(action)
            self.pipeline.generate_asset(job.project_id, kind, asset_id, image=job.asset_image)
            self.queue.add_progress(job.id, action)
        else:
            raise ValueError(f"Unknown job kind {job.kind!r}")

    def _beat(self) -> None:
        while not self._stopping.wait(HEARTBEAT_SECONDS):
            job_id = self._current
            if job_id is not None:
                self.queue.heartbeat(job_id)

    def _on_signal(self, signum: int, frame) -> None:
        log_event(logger, logging.INFO, "stopping after the current job", signal=signal.Signals(signum).name)
        self.stop()
        # A second signal stops the worker at once; the job's heartbeat then goes stale.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.default_int_handler)


def main() -> None:
    configure_logging()
    pipeline = Pipeline()
    Worker(pipeline, JobQueue(pipeline.store.sessions)).run_forever(get_settings().mythra_worker_poll_seconds)


if __name__ == "__main__":
    main()
