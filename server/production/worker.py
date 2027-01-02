"""Runs queued jobs (server/production/jobs.py) until stopped.

    python -m server.production.worker   # Ctrl+C or SIGTERM stops it once the jobs it holds finish

A worker runs several jobs at once, and several targets of each, one per thread (MYTHRA_WORKER_THREADS), as far as
JobQueue.start_generation allows: every model's limit (server/model_limits.toml) counts across workers, so one worker
or several start no more than the model takes. How long it waits when it can start nothing is the
MYTHRA_WORKER_POLL_SECONDS setting.

A target waits, rather than starts, while one of its dependencies is being generated, or may still be by a job queued
before its own: "redo the keyframe", then "make the video", makes the video from the new keyframe. If that job is a
change of a take and fails, the target fails too, rather than be made, and paid for, from the take the change was to
replace. So it does when that job is a redo that named the outputs it was to make again (Job.remake) and ended without
this one, failed or stopped. A failure or a cancel stops a job from starting more targets; those it started finish,
since they're paid for. A cancel does so from the moment it's answered: whatever the worker last read of the job, the
queue refuses to start a target of one asked to cancel (JobQueue.start_generation). A job asked to cancel ends cancelled
only when that left something of it unmade (Worker._left_undone): when what it was making was the last of it, it ends
succeeded.

No job but a change of a take starts an output its step refuses to make as things are (Readiness.refused, and
Pipeline.scene_work for a scene run), or one that isn't ready and has nothing to wait for (Readiness.blockers: what it's
made from isn't done, with nothing earlier to make it, or the user has something to do first). Neither calls a model, so
neither is such a failure. The job leaves the output for last, with what's made from it, looks at it again each time it
looks for what to start, makes it if what holds it back has gone meanwhile, and otherwise makes the rest and ends
failed, naming what it couldn't make. (A scene run names only what a step refuses: it's to make what can run, so it
leaves out what isn't ready without a word.) It waits for an earlier job that may still remake what the output is made
from, as for any target, but for nothing else once only such outputs are left (a scene run still waits for whatever is
being made in the project, or queued before it, since that can give it more).

A redo can name the outputs it makes again, each with the take in use that the person who asked was shown, and the model
they were shown (Job.remake). It leaves out, without a word, one whose take in use is another by its turn, as a run
leaves what another job made, and one that lost its place in the scene. When the step is made with another model by
then, it makes nothing more and fails, saying so: it never pays for a model that nobody was shown. So does a run that
names the outputs it's for (Job.only), which makes those of them that still need work, and nothing else of the step
that has come to need some since.

A scene run can be asked to leave steps out (Job.without): the videos, and what's made from them. It never starts
those, whatever else changes while it goes on, and ends without a word of them once the rest is made.

A target whose request a provider refused for a rate limit, making nothing, is put off rather than failed: the model is
left alone for a while (server/production/backoff.py), and the target starts again from the beginning after it. Nothing
that may have been paid for is started again (see Pipeline.run_target): a target that had made part of its output (some
of a staged keyframe's layers) fails, but its model is left alone all the same. A worker told to stop doesn't wait: a
job that would fails, and so does a later one it holds that waited for what that job was to make.

What a run makes without calling its step's model (a project's track copied in, a keyframe cropped out of another's, a
take cleared since it isn't needed: Plan.calls_model) waits for no model and counts toward no limit. Since the project
can be edited between the look that finds so and the run, a run is given the one model it was counted for (ModelUse),
and can call no other: when it needs another by then, it calls none, and its target goes back first in its job's list
(OtherModelError), to be looked at again and wait for that one.

Every few minutes, it deletes for good the projects and scenes whose time in the trash is up
(server/production/trash.py). In a public demo (MYTHRA_DEMO), it runs only the mock models, and deletes expired guests
with everything they made as often (server/deployment/demo.py).
"""

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial

from server.auth.users import UserStore
from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.config import get_settings
from server.constants.ai_platforms import Model
from server.deployment.demo import DEMO_PLATFORMS, NOT_IN_DEMO, sweep_guests
from server.logs import configure_logging, log_context, log_event
from server.production.backoff import Attempt, Backoff
from server.production.context import ModelUse, OtherModelError
from server.production.failures import Failure, failure_of
from server.production.jobs import HEARTBEAT_SECONDS, CancelRequestedError, DailyLimitError, FailedAt, Job, JobQueue
from server.production.limits import LimitSource
from server.production.models import AssetKind, required
from server.production.pipeline import (
    NotReady,
    OutputError,
    Pipeline,
    Refused,
    StepFailedError,
    StepNotReadyError,
    StepPutOffError,
)
from server.production.states import NEEDS_WORK, SlotState
from server.production.steps.registry import step_label
from server.production.store import ProjectNotFoundError, SceneNotFoundError
from server.production.target import Action
from server.production.workflow import workflow_files

# Named explicitly: run with -m, __name__ is "__main__", which isn't under the server logger.
logger = logging.getLogger("server.production.worker")

# Most jobs a worker holds at once. It claims a job while it has a free thread, and jobs that wait on others don't
# take one, so this keeps a worker from claiming every queued job when they all wait.
MAX_JOBS = 50
# Times a scene run makes one output before it fails, when making it leaves it still needing work.
MAX_RUNS_PER_ACTION = 2
# How often a worker deletes what's past its time: projects and scenes in the trash and, in a demo, guests.
SWEEP_EVERY = timedelta(minutes=10)
# What the person is told when the worker stops while a job waits out a provider's rate limit.
STOPPED_WAITING = (
    "Mythra's worker was stopped while this, or a job before it, waited for a provider that takes no more requests for "
    "now. Run it again."
)

# Why an output isn't made from another's take in use (kept), which a job before its own was to replace: a change of it
# failed, or a redo that named it (Job.remake) ended without it.
CHANGE_FAILED = (
    "The change of {kept} failed, so {output} wasn't made from the take before it. Run {again} again to use that take."
)
NOT_MADE_AGAIN = (
    "The job that was to make {kept} again ended without it, so {output} wasn't made from the take there is. Run "
    "{again} again to use that take."
)


@dataclass
class _Run:
    """A job a worker holds: what it has left to start, what it's generating, and how it went so far."""

    job: Job
    # Whether its targets get a new take even when they're done.
    redo: bool
    # Whether a target must be ready (its dependencies done, nothing asked of the user) to start. A change of a take
    # needs only what the step is made from now, as an upload does, though it still waits while that's being made.
    needs_ready: bool
    # What it still has to start; None for a scene run, which looks for what can run each time instead.
    pending: list[Action] | None
    running: dict[Action, Future] = field(default_factory=dict)
    # What waits out a rate limit, its own request's or another's to the same model, until it's found to be over.
    waited: set[Action] = field(default_factory=set)
    done: list[Action] = field(default_factory=list)
    errors: list[BaseException] = field(default_factory=list)
    # Whether a target of it came to need another model as it started, so it's to look again before other jobs do.
    looks_first: bool = False
    # What it waits to start and why, as last recorded on the job.
    waits: list[tuple[Action, str]] = field(default_factory=list)
    # What it can't make as things are, as of its last look: what its steps refuse to make, and what isn't ready with
    # nothing to wait for. They aren't failures, so the rest is still made.
    held_back: list[Refused | NotReady] = field(default_factory=list)
    # Of what it still has to start, what it won't make as things are, as of its last look: what's held back, and
    # what's made from that, directly or through others. It doesn't go on for these alone.
    left_out: set[Action] = field(default_factory=set)
    # Whether it starts nothing more: it was asked to cancel, or it isn't running any more, since another worker failed
    # it when its heartbeat went stale (see Worker._refresh). A cancel that came after the worker's look is told by the
    # queue, which refuses to start a target of the job (Worker._claim). One asked to cancel ends by whether that left
    # anything of it unmade (Worker._left_undone); one that isn't running any more has its end recorded already, and is
    # only let go of (Worker._finish).
    cancelled: bool = False
    # Whether a look at its scene or project found none, since that was deleted meanwhile, which asked its jobs to
    # cancel: it ends cancelled, since what was left of it isn't known (see Worker._look_failed).
    gone: bool = False
    # Whether it has nothing left to start: its list is empty or only has what it leaves out, or a scene run found
    # nothing to do.
    exhausted: bool = False
    # A scene run's: whether reference images (or sets) were being made, or about to be, as it last looked at its scene.
    # It left what they put out of date for later, so it looks again before it ends.
    images_coming: bool = False

    @property
    def starting(self) -> bool:
        """Whether it may start more targets."""
        return not (self.errors or self.cancelled or self.exhausted)

    @property
    def finished(self) -> bool:
        return not self.running and not self.starting


class Worker:
    def __init__(
        self,
        pipeline: Pipeline,
        queue: JobQueue,
        name: str | None = None,
        *,
        threads: int | None = None,
        limits: LimitSource | None = None,
        demo: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """demo: whether this is a public demo's worker, which deletes expired guests as it goes (sweep). clock: what
        waits after a provider's rate limit are measured by."""
        self.pipeline = pipeline
        self.demo = demo
        self.queue = queue
        self.name = name or f"{socket.gethostname()}:{os.getpid()}"
        self.threads = threads or get_settings().mythra_worker_threads
        self.limits: LimitSource = limits or pipeline.settings
        self.backoff = Backoff(clock)
        self._runs: dict[int, _Run] = {}
        # The IDs of the jobs given up because the worker was stopped while they waited out a rate limit, or for a job
        # that did.
        self._stopped_waiting: set[int] = set()
        # The IDs of the jobs held, replaced whole, so the heartbeat thread reads them without a lock.
        self._held: frozenset[int] = frozenset()
        self._pool = ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="generation")
        # Set when a generation ends, so the worker looks for what can start next without waiting for a poll.
        self._wake = threading.Event()
        self._stopping = threading.Event()
        # Set once it holds no more jobs after stopping, until when their heartbeats go on.
        self._finished = threading.Event()

    def run_once(self) -> Job | None:
        """Claim one job and run it to the end, returning it as it finished, or None when no job is queued."""
        job = self.queue.claim(self.name)
        if job is None:
            return None
        self._hold(job)
        while job.id in self._runs:
            self.schedule(claim=False)
            if job.id in self._runs:
                # While it's generating, the next pass waits for a generation to end, so it never uses the database
                # alongside one (tests share one connection between them); otherwise it checks again after a poll.
                generating = self._free_threads() < self.threads
                self.wait(None if generating else get_settings().mythra_worker_poll_seconds)
        return self.queue.get(job.id)

    def run_forever(self, poll_seconds: float = 1.0) -> None:
        """Run jobs until stop() or SIGTERM/SIGINT and the held jobs finish; a second signal stops at once."""
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)
        heartbeat = threading.Thread(target=self._beat, name="heartbeat", daemon=True)
        heartbeat.start()
        log_event(logger, logging.INFO, "worker started", worker=self.name, threads=self.threads)
        swept: float | None = None
        try:
            while not (self._stopping.is_set() and not self._runs):
                if swept is None or time.monotonic() - swept >= SWEEP_EVERY.total_seconds():
                    self.sweep()
                    swept = time.monotonic()
                self.schedule(claim=not self._stopping.is_set())
                self.wait(poll_seconds)
        finally:
            self._stopping.set()
            self._finished.set()
            heartbeat.join()
            self._pool.shutdown()
        log_event(logger, logging.INFO, "worker stopped", worker=self.name)

    def sweep(self) -> None:
        """Delete for good the projects and scenes whose time in the trash is up (each on its own, see trash.purge), and
        a demo's expired guests with what they made. Either failing whole is logged, and the next sweep tries again."""
        self._try("purging the trash", self.pipeline.purge_trash)
        if self.demo:
            users = UserStore(self.pipeline.store.sessions)
            self._try("sweeping guests", lambda: sweep_guests(self.pipeline, users, self.queue, datetime.now(UTC)))

    def _try(self, what: str, sweep: Callable[[], object]) -> None:
        try:
            sweep()
        except Exception as error:
            failure = failure_of(error)
            log_event(logger, logging.ERROR, f"{what} failed", error=failure.detail, ref=failure.ref, exc_info=True)

    def stop(self) -> None:
        self._stopping.set()
        self._wake.set()

    def schedule(self, claim: bool = True) -> None:
        """One pass: take in finished generations, start what the held jobs can start, claim more jobs while threads
        are free (with claim), and finish the jobs that are done."""
        self._collect()
        self._refresh()
        # First those with a target that came to need another model. It isn't being made until it's started again, and
        # an earlier job that waited for it would make, and pay for, something from the take it's to replace.
        for run in sorted(self._runs.values(), key=lambda run: not run.looks_first):
            run.looks_first = False
            self._start(run)
        while claim and self._free_threads() > 0 and len(self._runs) < MAX_JOBS:
            job = self.queue.claim(self.name)
            if job is None:
                break
            self._start(self._hold(job))
        for run in list(self._runs.values()):
            if run.finished:
                self._finish(run)

    # Jobs

    def _hold(self, job: Job) -> _Run:
        with log_context(job=job.id, project=job.project_id, scene=job.scene):
            log_event(logger, logging.INFO, "job started", kind=job.kind, step=job.step)
        run = _Run(
            job,
            redo=job.kind in ("redo", "generate_asset", "change_take"),
            needs_ready=job.kind != "change_take",
            pending=[],
        )
        try:
            run.pending = self._actions(job)
        except Exception as error:
            self._look_failed(run, error)
        self._runs[job.id] = run
        self._held = frozenset(self._runs)
        return run

    def _actions(self, job: Job) -> list[Action] | None:
        """What a job runs, or None for a scene run (it runs whatever can run, until nothing can)."""
        # The fields a job of its kind always has (JobQueue sets them).
        missing = f"{job.kind} job {job.id} has no"
        if job.kind == "run_all":
            required(job.scene, f"{missing} scene")
            return None
        if job.kind in ("run", "redo"):
            scene, step = required(job.scene, f"{missing} scene"), required(job.step, f"{missing} step")
            targets = self.pipeline.targets(
                job.project_id, scene, step, job.shot, effect=job.effect, location=job.asset_id,
                redo=job.kind == "redo",
            )
            if job.remake is not None:
                # In the step's order, so one drawn with another comes after it, and without a shot the script has lost.
                targets = [each for each in targets if job.remake.take_of(each.shot, each.effect) is not None]
            if job.only is not None:
                # In the step's order too. What an earlier one of them puts out of date isn't added.
                targets = [each for each in targets if job.only.names(each.shot, each.effect, each.location)]
            return [Action(step, target) for target in targets]
        if job.kind == "generate_asset":
            kind: AssetKind = required(job.asset_kind, f"{missing} asset")
            asset_id = required(job.asset_id, f"{missing} asset")
            step = job.step or "reference_image"
            return [self.pipeline.asset_action(job.project_id, kind, asset_id, image=job.asset_image, step=step)]
        if job.kind == "make_film":
            # What needs work by the time each could start (a worker skips what's done then).
            return self.pipeline.film_actions(job.project_id)
        if job.kind == "change_take":
            # Checked again, as when it was queued: the take, the image it's of, or a reference may be gone since.
            take = required(job.take, f"{missing} take")
            action = job.change_action()
            target = action.target
            if target.is_asset:
                kind, asset_id = target.asset_ref
                return [self.pipeline.asset_change_action(
                    job.project_id, kind, asset_id, take, image=target.image, references=job.references,
                    step=action.step, change=job.change or "",
                )]
            return [self.pipeline.change_action(
                job.project_id, target.scene_number, action.step, take, shot=target.shot, effect=target.effect,
                location=target.location, references=job.references, change=job.change or "", shots=job.shots,
                keep_as_rule=job.keep_as_rule, if_current=job.if_current,
            )]
        raise ValueError(f"Unknown job kind {job.kind!r}")

    def _look_failed(self, run: _Run, error: Exception) -> None:
        """Note what kept a job from being looked at, which it fails for. But one that finds no scene or no project,
        since its own was deleted between the worker's looks, isn't a failure: the deletion asked the job to cancel at
        the same moment (or the job has gone with it), so it's cancelled, as if the worker had read that first."""
        if isinstance(error, (ProjectNotFoundError, SceneNotFoundError)):
            asked = self.queue.jobs([run.job.id])
            if not asked or asked[0].cancel_requested:
                run.cancelled = run.gone = True
                return
        run.errors.append(error)

    def _refresh(self) -> None:
        """Bring the held jobs up to date, to see which were asked to cancel. One asked after this look, in the same
        pass, is found when the queue refuses to start a target of it (_claim)."""
        for job in self.queue.jobs(list(self._runs)):
            run = self._runs[job.id]
            run.job = job
            # Not running any more: marked failed by another worker when its heartbeat went stale.
            run.cancelled = job.cancel_requested or job.status != "running"

    def _finish(self, run: _Run) -> None:
        job = run.job
        del self._runs[job.id]
        self._held = frozenset(self._runs)
        if job.status != "running":
            return
        with log_context(job=job.id, project=job.project_id, scene=job.scene):
            if run.errors:
                self._fail(job, run.errors)
            elif run.cancelled:
                # Asked to stop, it never fails for what it holds back: it ends by whether stopping left anything.
                if self._left_undone(run):
                    self.queue.finish(job.id, "cancelled")
                    log_event(logger, logging.INFO, "job cancelled", done=len(run.done))
                else:
                    self.queue.finish(job.id, "succeeded")
                    log_event(logger, logging.INFO, "job finished", done=len(run.done))
            elif run.held_back:
                lead = "Everything else it could make is made, but " if run.done else ""
                self._fail(job, [each.error(mid_sentence=bool(lead)) for each in run.held_back], lead)
            else:
                self.queue.finish(job.id, "succeeded")
                log_event(logger, logging.INFO, "job finished", done=len(run.done))

    def _left_undone(self, run: _Run) -> bool:
        """Whether a job asked to cancel leaves anything of it unmade, now that what it was making is finished. When it
        doesn't, the cancel changed nothing, and the job ends succeeded.

        For a list, that's whatever is still in it: what it hadn't started, what it left out as things were, and what
        was put off (_collect put it back). For a scene run, it's whatever one more look at its scene finds: something
        to make, something a step refuses, or something a scene run waits for before it looks again, as in _start (a
        reference image on its way, anything else being made in the project, or a job queued before it that's
        unfinished). That look reads the project as any pass does, asks no model and starts nothing. One that fails
        counts as something left, so the job ends cancelled, as it was asked to, rather than failed for a look that
        only its end needed. So does one whose scene or project was deleted, which is what asked its jobs to cancel:
        there's none to look at."""
        if run.gone:
            return True
        if run.pending is not None:
            return bool(run.pending)
        try:
            candidates = self._candidates(run)
            return bool(candidates or run.held_back or run.images_coming or self._project_busy(run.job))
        except (ProjectNotFoundError, SceneNotFoundError):
            return True
        except Exception:
            log_event(logger, logging.WARNING, "looking at a cancelled job's scene failed", exc_info=True)
            return True

    def _fail(self, job: Job, errors: Sequence[BaseException], lead: str = "") -> None:
        """End a job as failed, telling the first of its errors, after lead, and how many more there are; and the same
        in parts, where that error is one output's (_failed_at)."""
        first, more = errors[0], len(errors) - 1
        failure = _failure(first)
        message = lead + failure.message
        if more:
            message += f" (and {more} more failed)"
        self.queue.finish(job.id, "failed", message, _failed_at(first, more, rest_made=bool(lead)))
        traceback = not failure.expected and not isinstance(first, ProviderError)
        log_event(logger, logging.WARNING if failure.expected else logging.ERROR, "job failed",
                  exc_info=first if traceback else False, error=failure.detail, ref=failure.ref, more=more or None)

    # Targets

    def _start(self, run: _Run) -> None:
        """Start the targets of a job that can start now, as threads are free, and record why the others wait.

        Everything it records happens before the targets start, so a worker with one thread never uses the database
        alongside its generation (tests share one connection between them).
        """
        if not run.starting:
            self._set_waiting(run, [])
            return
        job = run.job
        waits: list[tuple[Action, str]] = []
        claimed: dict[Action, ModelUse] = {}
        try:
            candidates = self._candidates(run)
            if not candidates:
                # A scene run waits while anything in the project may still make more of its outputs ready.
                run.exhausted = run.pending is not None or not (
                    run.running or run.images_coming or self._project_busy(job)
                )
            elif self._free_threads() == 0:
                waits = [(action, self._busy_reason()) for action in candidates if action not in run.left_out]
            else:
                waits = self._claim(run, candidates, claimed)
                if run.pending is not None and not (claimed or waits or run.running):
                    # All that's left is what it leaves out, and nothing it still makes can change that.
                    run.exhausted = True
            # First, so the person sees what won't be made while the job can still be stopped, or the script fixed.
            waits = [(each.action, each.reason) for each in run.held_back] + waits
        except Exception as error:
            self._look_failed(run, error)
        self._set_waiting(run, waits if run.starting else [])
        for action, use in claimed.items():
            if run.pending is not None:
                run.pending.remove(action)
            future = run.running[action] = self._pool.submit(self._generate, job, action, run.redo, use)
            # Called once the generation counts as done, so the pass it wakes the worker for finds it so.
            future.add_done_callback(lambda _: self._wake.set())
        if run.pending is not None and not run.pending:
            run.exhausted = True

    def _claim(
        self, run: _Run, candidates: list[Action], claimed: dict[Action, ModelUse]
    ) -> list[tuple[Action, str]]:
        """Start generations of the candidates that can start now (adding them to claimed, for the caller to run, each
        with what it may ask of models), returning those that wait and why. Those that can't be made as things are,
        since their step refuses to or they aren't ready with nothing to wait for, are noted on the run (held_back), as
        is all it leaves out for them (left_out). A target that waited for a take that was to be replaced and wasn't
        (_not_replaced) raises StepFailedError, as does one of a redo or a run that names another model than its step's
        now (Job.remake, Job.only), and one whose model's limit for the day is used up fails, which all stop the job.
        The limit is recorded on the output, unless the job is a change of one of its takes, which leaves it as it was.
        A job asked to cancel since the worker last read it starts nothing more here: the queue refuses its next target
        (CancelRequestedError), which is noted on the run (cancelled), and what it claimed before that is still run."""
        job = run.job
        in_flight = {action for _, action in self.queue.generations(job.project_id)}
        unfinished = self.queue.for_project(job.project_id, ("queued", "running"))
        # Read after what's being made and who may still make it, so what finishes between the looks counts as made, and
        # what a step refuses is judged by it, not by what was there before.
        readiness = self.pipeline.readiness(job.project_id, job.scene, candidates, change=job.kind == "change_take")
        # And once more, for what another worker started meanwhile for a later job: it's waited for too.
        in_flight |= {action for _, action in self.queue.generations(job.project_id)}
        earlier = [other for other in unfinished if other.id < job.id]
        # Read after what's being made, so what they still finished counts as made.
        stopped = [
            other for other in self.queue.jobs([other_id for other_id in self._stopped_waiting if other_id < job.id])
            if other.project_id == job.project_id
        ]
        # Read after the unfinished jobs, so a change that fails between the two looks isn't missed.
        not_replaced = self._not_replaced(run)
        # What of the outputs they name earlier jobs won't make, since another take is in use by now.
        left = self.queue.leaves([*earlier, *stopped])

        def covers(other: Job, output: Action, state: SlotState) -> bool:
            return other.covers(output, state in NEEDS_WORK) and (other.id, output) not in left

        def blocker(action: Action) -> str | None:
            """Why the action waits for a dependency being made, or one that an earlier job may still remake."""
            blockers = readiness[action].blockers

            def said(output: Action) -> str:
                """An output as the pages say it, such as "the reference images of character Hero"."""
                return f"the {step_label(output.step)} of {blockers.name(output.target)}"

            for dep, state in blockers.dependencies.items():
                if dep in in_flight:
                    # Worded so that no verb has to agree with a label, which can be plural (reference images).
                    return f"Waits for {said(dep)}, being made now"
                # One of its own targets that it starts first (a keyframe drawn with an earlier shot's).
                if dep in run.running or (
                    run.pending is not None and dep in run.pending and (run.redo or state in NEEDS_WORK)
                ):
                    return f"Waits for {said(dep)}, which this job makes first"
                if any(covers(other, dep, state) for other in stopped):
                    # It won't be made, and this would use, and pay for something made from, what's there from before.
                    raise self._stop_waiting(job)
                other = next((other for other in earlier if covers(other, dep, state)), None)
                if other is not None:
                    return f"Waits for job {other.id}, which may remake {said(dep)}"
                kept = not_replaced.get(dep)
                if kept is not None and state not in NEEDS_WORK:
                    # It would be made, and paid for, from the take that was to be replaced. (One that needs work can't
                    # be used as it is anyway, which is said below.)
                    # Said twice: naming the output, and for where it's named already (a job's failure in parts), as
                    # "this", since "it" would be the other one.
                    output, told = kept
                    raise StepFailedError(
                        told.format(kept=said(output), output=said(action), again="it"),
                        output=action,
                        reason=told.format(kept=said(output), output="this", again="this"),
                    )
            return None

        if run.pending is not None:
            # What a scene run's steps refuse is found with its candidates.
            run.held_back = []
        run.left_out = set()
        waits: list[tuple[Action, str]] = []
        startable = []
        for action in candidates:
            state = readiness[action]
            if job.remake is not None and run.pending is not None:
                if state.remakeable is None or state.remakeable != _replaces(job, action):
                    # Not as the person who asked saw it: another take is in use by now (another job's, or their own),
                    # or the scene does without it.
                    run.pending.remove(action)
                    continue
                if str(state.model) != job.remake.model:
                    raise _another_model(action, state.model, f"made again with {job.remake.model}")
            if (not run.redo and state.state not in NEEDS_WORK) or (job.only is not None and not state.placed):
                # Another job made it meanwhile, or the scene does without it.
                if run.pending is not None:
                    run.pending.remove(action)
                continue
            # Before what its step refuses: a job queued before this one may remake what the refusal rests on.
            reason = blocker(action)
            if reason is not None:
                waits.append((action, reason))
                continue
            if run.needs_ready:
                held = NotReady.found(action, state.blockers) if state.blockers else state.refused
                if held is not None:
                    run.held_back.append(held)
                    run.left_out.add(action)
                    continue
            if job.only is not None and state.model is not None and str(state.model) != job.only.model:
                # Asked only of what could start now, whose plan says whether it calls a model at all.
                raise _another_model(
                    action, state.model, f"made with {job.only.model}" if job.only.model else "made"
                )
            startable.append(action)
        # What's made from those waits for what this job was to make first and won't, so it would wait for ever. Looked
        # for until no more is found, since an edit can have put a target before what it's made from.
        while behind := {
            action for action, _ in waits
            if action not in run.left_out and not run.left_out.isdisjoint(readiness[action].blockers.dependencies)
        }:
            run.left_out |= behind
        waits = [(action, reason) for action, reason in waits if action not in run.left_out]
        free = self._free_threads()
        # The limits as they are now (the settings page may have changed them), the same for every action here.
        limits = self.limits.current_limits()
        for action in startable:
            state = readiness[action]
            limit = None if state.model is None else limits.limit_for(state.model)
            # Taken before asking whether the model is left alone, so a refusal just after it counts for both once.
            attempt = None if limit is None else self.backoff.attempt(limit.key)
            reason = None if attempt is None else self.backoff.reason(attempt.key)
            if attempt is not None and self._stopping.is_set() and (reason is not None or action in run.waited):
                # A clip submitted after a wait could still be under way when the time to stop runs out, and be paid
                # for and lost. Its output is left as it was.
                run.errors.append(self._stop_waiting(job))
                break
            if reason is not None:
                run.waited.add(action)
                waits.append((action, reason))
                continue
            run.waited.discard(action)
            if len(claimed) >= free:
                waits.append((action, self._busy_reason()))
                continue
            try:
                reason = self.queue.start_generation(job, action, limit, state.exclusive)
            except CancelRequestedError:
                # Asked to cancel since the worker last read it (_refresh), or as it was claimed: it starts nothing
                # more in this pass either. The target stays in its list, or in its scene, as left unmade.
                run.cancelled = True
                break
            except DailyLimitError as error:
                if job.kind == "change_take":
                    take = required(job.take, "A change has a take")
                    failed = self.pipeline.fail_change(job.project_id, job.scene, action, take, str(error))
                else:
                    failed = self.pipeline.fail_target(job.project_id, job.scene, action, str(error))
                run.errors.append(failed)
                break
            if reason is None:
                claimed[action] = self._use(state.model, attempt)
            else:
                waits.append((action, reason))
        return waits

    def _use(self, model: Model | None, attempt: Attempt | None) -> ModelUse:
        """What a run may ask of models: the one it's started for, whose attempt is told how its calls go."""
        if model is None or attempt is None:
            return ModelUse(None)
        return ModelUse(str(model), partial(self.backoff.refused, attempt), partial(self.backoff.made, attempt))

    def _stop_waiting(self, job: Job) -> StepFailedError:
        """The error of a job that the stopping worker doesn't wait any longer for, which later jobs then go by."""
        self._stopped_waiting.add(job.id)
        return StepFailedError(STOPPED_WAITING)

    def _not_replaced(self, run: _Run) -> dict[Action, tuple[Action, str]]:
        """What the job isn't made from as it is, each with the output whose take in use a job before it was to replace
        and didn't, while this one was queued behind it, and how that's told (CHANGE_FAILED, NOT_MADE_AGAIN): that
        output itself, whose change failed or which a redo named and ended without (JobQueue.unmade); and after a failed
        change, for a scene run, which waits for what's behind a reference image or set too (see _candidates), what its
        scene made from one of those, directly or through others. Nothing for a change, which is made from its own
        take."""
        found: dict[Action, tuple[Action, str]] = {}
        if not run.needs_ready:
            return found
        job = run.job
        for output in self.queue.unmade(job):
            found[output] = (output, NOT_MADE_AGAIN)
        for change in self.queue.failed_changes(job):
            changed = change.change_action()
            found[changed] = (changed, CHANGE_FAILED)
            if run.pending is None and changed.target.is_asset:
                scene = required(job.scene, "A scene run has a scene")
                behind = self.pipeline.made_from(job.project_id, scene, changed)
                found |= dict.fromkeys(behind, (changed, CHANGE_FAILED))
        return found

    def _set_waiting(self, run: _Run, waits: list[tuple[Action, str]]) -> None:
        if waits != run.waits:
            self.queue.set_waiting(run.job, waits)
            run.waits = waits

    def _busy_reason(self) -> str:
        return f"Waits for this worker, which runs {self.threads} at a time"

    def _project_busy(self, job: Job) -> bool:
        """Whether the job's project is generating anything, or has a job queued before this one that's unfinished."""
        if self.queue.generations(job.project_id):
            return True
        return any(other.id < job.id for other in self.queue.for_project(job.project_id, ("queued", "running")))

    def _candidates(self, run: _Run) -> list[Action]:
        """The job's targets that it isn't generating already: what's left of its list, or what can run in its scene
        (noting on the run what can't, since its step refuses it)."""
        if run.pending is not None:
            return [action for action in run.pending if action not in run.running]
        job = run.job
        # Read before the outputs: an image that's done meanwhile is waited for once more, never missed.
        in_flight = {action for _, action in self.queue.generations(job.project_id) if action.target.is_asset}
        unfinished = self.queue.for_project(job.project_id, ("queued", "running"))
        # A scene's job can have a location too, the place it's for, and makes no image.
        image_jobs = [other for other in unfinished
                      if other.id < job.id and other.scene is None and other.asset_id is not None]
        run.images_coming = bool(in_flight or image_jobs)

        def coming(image: Action) -> bool:
            return image in in_flight or any(other.covers(image, True) for other in image_jobs)

        scene = required(job.scene, "A scene run has a scene")
        work = self.pipeline.scene_work(job.project_id, scene, coming, without=job.without)
        # One it's making still needs work until it's saved, and an edit meanwhile can have its step refuse it.
        run.held_back = [each for each in work.refused if each.action not in run.running]
        candidates = []
        for action in work.actions:
            if action in run.running:
                continue
            if run.done.count(action) >= MAX_RUNS_PER_ACTION:
                raise RuntimeError(f"{action.step} for {action.target.describe()} still needs work after running")
            candidates.append(action)
        return candidates

    def _generate(self, job: Job, action: Action, redo: bool, use: ModelUse) -> None:
        """Run one target of a job, in a thread of the pool. use: what it may ask of models."""
        done = False
        try:
            with log_context(job=job.id, project=job.project_id, scene=job.scene):
                if job.kind == "change_take":
                    # A script's change can be without words (see JobQueue.enqueue_change).
                    take, change = required(job.take, "A change has a take"), job.change or ""
                    self.pipeline.change_take(job.project_id, job.scene, action, take=take, change=change,
                                              references=job.references, shots=job.shots,
                                              keep_as_rule=job.keep_as_rule, if_current=job.if_current,
                                              user_id=job.user_id, use=use)
                    done = True
                else:
                    # Not one it left after all, as one that a redo or a run names can be.
                    done = self.pipeline.run_target(job.project_id, job.scene, action, redo=redo,
                                                    instead_of=_replaces(job, action), named=job.only is not None,
                                                    user_id=job.user_id, use=use)
        except OtherModelError as error:
            with log_context(job=job.id, project=job.project_id, scene=job.scene):
                log_event(logger, logging.INFO, "to be looked at again", step=action.step,
                          target=action.target.describe(), reason=str(error))
            raise
        finally:
            self.queue.finish_generation(job, action, done)

    def _collect(self) -> None:
        """Take in the generations that ended since the last pass. One that was put off, or that came to need another
        model than it was started for, goes back first in its job's list; a scene run finds it again, as its output
        still needs work."""
        for run in self._runs.values():
            put_off: list[Action] = []
            for action, future in list(run.running.items()):
                if not future.done():
                    continue
                del run.running[action]
                error = future.exception()
                if error is None:
                    run.done.append(action)
                elif isinstance(error, (StepPutOffError, OtherModelError)):
                    put_off.append(action)
                    if isinstance(error, StepPutOffError):
                        run.waited.add(action)
                    else:
                        # It waited out nothing, so even a worker told to stop starts it again, if its model may be
                        # asked.
                        run.looks_first = True
                else:
                    run.errors.append(error)
            if put_off:
                run.exhausted = False
                if run.pending is not None:
                    run.pending[:0] = put_off

    def _free_threads(self) -> int:
        return self.threads - sum(len(run.running) for run in self._runs.values())

    # Waiting and stopping

    def wait(self, timeout: float | None) -> None:
        """Wait until a generation ends, or timeout seconds (None: however long it takes)."""
        self._wake.wait(timeout)
        self._wake.clear()

    def _beat(self) -> None:
        """Keep the held jobs' heartbeats going, while the worker stops too: without them, another worker would take a
        job it's still finishing for a dead worker's, and fail it."""
        while not self._finished.wait(HEARTBEAT_SECONDS):
            if self._held:
                self.queue.heartbeat(self._held)

    def _on_signal(self, signum: int, frame) -> None:
        log_event(logger, logging.INFO, "stopping once the held jobs finish", signal=signal.Signals(signum).name)
        self.stop()
        # A second signal stops the worker at once; its jobs' heartbeats then go stale.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.default_int_handler)


def main() -> None:
    configure_logging()
    # A workflow file that can't run stops the worker from starting, saying why.
    workflow_files()
    pipeline = Pipeline()
    # Clients get their providers' keys from the settings page's; a secret key file that can't be read stops the
    # worker from starting, saying why.
    pipeline.keys.check()
    BaseClient.use_key_source(pipeline.keys)
    settings = get_settings()
    # A demo runs only the mock models, as its API does.
    BaseClient.use_platforms(DEMO_PLATFORMS if settings.mythra_demo else None, NOT_IN_DEMO)
    worker = Worker(pipeline, JobQueue(pipeline.store.sessions), threads=settings.mythra_worker_threads,
                    demo=settings.mythra_demo)
    worker.run_forever(settings.mythra_worker_poll_seconds)


def _replaces(job: Job, action: Action) -> int | None:
    """The take of an output that a job makes a new one in place of, when it's only to replace that one (Job.remake)."""
    return None if job.remake is None else job.remake.take_of(action.target.shot, action.target.effect)


def _another_model(action: Action, model: Model | None, not_done: str) -> StepFailedError:
    """Why a job that names the model its outputs are made with (Job.remake, Job.only) makes no more of them: their step
    is made with another now, which nobody was shown."""
    now = f"{step_label(action.step, start=True)} is made with {model} now"
    return StepFailedError(f"{now}, so nothing more was {not_done}")


def _failure(error: BaseException) -> Failure:
    """How a job's failure is told and logged. A step's failure was already told on its slot or by its output's
    status, and logged, as was what kept a step from running; a missing shot or image is a problem with the project,
    written for the person (a KeyError or an IndexError is a bug). Anything else goes by failure_of."""
    project = isinstance(error, (StepFailedError, StepNotReadyError, ValueError, LookupError))
    if project and not isinstance(error, (KeyError, IndexError)):
        message = str(error) or type(error).__name__
        return Failure(message, message, None, True)
    return failure_of(error)


def _failed_at(error: BaseException, more: int, *, rest_made: bool) -> FailedAt | None:
    """A job's failure in parts (Job.failure), when its first error is one output's and says why apart from naming it
    (OutputError). A job that couldn't be started, one whose worker was stopped, or something going wrong in Mythra
    outside the making of an output has only its message."""
    if not isinstance(error, OutputError) or error.output is None or error.reason is None:
        return None
    return FailedAt(error.output, error.reason, more=more, rest_made=rest_made)


if __name__ == "__main__":
    main()
