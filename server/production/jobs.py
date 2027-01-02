"""Runs queued for workers (server/production/worker.py), saved in PostgreSQL.

A worker claims a job by locking its row, so no two workers run the same job. Jobs run side by side, in one
project too, and so do a job's targets: each target a job works on is a generation, recorded here while it runs.
Generations decide what may start (start_generation): one at a time per output, as many per model as its limit
allows (server/production/limits.py), and nothing else in a project beside an exclusive step's (the script
step adds to the bible, which other runs' saves would conflict with). Nothing more of a job asked to cancel starts
either, from the moment the cancel is answered. Which targets a job waits for, rather than starting, is the worker's
to decide; jobs queued earlier come first where they touch the same outputs.

While a job runs, a worker updates its heartbeat. A running job whose heartbeat is too old belongs to a
worker that stopped; it's marked failed, not queued again, so paid work isn't repeated without asking.
"""

import dataclasses
import logging
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, delete, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, sessionmaker

from server.db.tables import (
    CharacterRow,
    GenerationRow,
    JobRow,
    LimitUseRow,
    LocationRow,
    PropRow,
    SceneRow,
    SlotRow,
    TakeRow,
)
from server.logs import log_event
from server.production.limits import Limit
from server.production.models import AssetKind, Only, Record, Remake, TakeInput, asset_kind, required
from server.production.names import names
from server.production.steps.reference_image_step import must_match_message
from server.production.steps.registry import all_steps, from_picture, step_label
from server.production.store import IN_TRASH, project_row, scene_row, target_matches
from server.production.target import PLACE, Action, Target

logger = logging.getLogger(__name__)

# change_take: a new take of an image, video or script output, changed from one of its takes as the user described.
# make_film: the whole film, its captions and its video, from the scenes put together (see film_step.py).
JobKind = Literal["run", "redo", "run_all", "generate_asset", "change_take", "make_film"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
FINISHED: tuple[JobStatus, ...] = ("succeeded", "failed", "cancelled")

# Workers update the heartbeat this often; a running job with a heartbeat older than STALE_AFTER is failed.
HEARTBEAT_SECONDS = 30
STALE_AFTER = timedelta(minutes=5)
# The advisory lock starting a generation takes, so two workers don't both take a model's last place.
GENERATIONS_LOCK = 7_301_001
MINUTE, DAY = timedelta(minutes=1), timedelta(days=1)


class JobNotFoundError(LookupError):
    pass


class JobFinishedError(Exception):
    """The job already finished, so it can't be cancelled."""


class ProjectBusyError(Exception):
    """A job is generating something an edit can't be saved beside (see JobQueue.ensure_editable)."""


class SceneRunGoesOnError(Exception):
    """A run of the whole scene isn't done, so it would go on from what a redo that names its outputs makes."""


class DailyLimitError(Exception):
    """A model's limit per day is used up, so a generation can't start until it frees up."""


class CancelRequestedError(Exception):
    """The job was asked to cancel, so no more of its targets start (see JobQueue.start_generation)."""


@dataclasses.dataclass(frozen=True)
class FailedAt:
    """The output a job failed at and why, apart from its error's sentence, which names both (see Job.failure)."""

    action: Action
    reason: str
    # How many more of the job's errors there were.
    more: int = 0
    # Whether the job made everything else it could: it left this out, and failed for it only at its end.
    rest_made: bool = False


class Job(Record):
    id: int
    project_id: str
    # None for bible asset jobs and the whole film's.
    scene: int | None
    kind: JobKind
    step: str | None
    shot: str | None
    effect: str | None
    # With a scene, the place of the scene that it's for (Target.location); for a run or a redo of a step that makes an
    # output for each place, none is for all of them. Without a scene, a bible asset.
    asset_kind: AssetKind | None
    asset_id: str | None
    # One of the asset's extra images; None for its main image.
    asset_image: str | None = None
    # What a job of its kind is given besides its target, kept together in its row's params (see _params), so a new
    # one is a field here and nothing in the database. A change_take job's: the take it changes, the change as the
    # user described it, and the takes of other images sent with the take it changes, in order; for a script, the
    # shots it rewrites (by ID; None for every shot), whether the words are kept as one of the project's rules, and
    # whether it's made only if the take is still in use, and up to date, when its turn comes.
    take: int | None = None
    change: str | None = None
    references: list[TakeInput] = []
    shots: list[str] | None = None
    keep_as_rule: bool = False
    if_current: bool = False
    # A run_all job's: the steps it was asked to leave out (from_picture), so the scene can be watched before its videos
    # are paid for; none for a run that makes everything.
    without: list[str] = []
    # A redo job's: the outputs of its step it makes again, as the person who asked saw them; None for all of them, or
    # its one shot or effect.
    remake: Remake | None = None
    # A run job's: the outputs of its step it's for, as the person who asked saw them; None for all of them that need
    # work, or its one shot or effect.
    only: Only | None = None
    # When a running job was first asked to stop (_ask_to_stop), kept with those; None for one that wasn't, one stopped
    # before it started, which ended then, and one stopped before this was recorded.
    stop_asked_at: datetime | None = None
    # Who queued it, whose calls its generations are (server/costs/); None for a job no one queued through the API.
    user_id: int | None = None
    status: JobStatus
    cancel_requested: bool
    # Each finished target: its step and target fields, such as {"step": "video", "scene": 1, "shot": "s1"}.
    progress: list[dict]
    # The targets a running job is generating now, the same way, in the order they started; none once it's finished.
    current: list[dict] = []
    # Whether one of those is an exclusive step's (the script), which no edit of the project is saved beside (see
    # JobQueue.ensure_editable); edits of anything but what it's generating are, otherwise.
    exclusive: bool = False
    # What a running job waits to start, the same way with why, such as {"step": "video", "scene": 1, "shot": "s2",
    # "reason": "Waits for kling/kling-4.0, which runs 1 at a time"}. First what it can't make as things are, since its
    # step refuses to, or what it's made from isn't done and nothing is to make it, or the user has something to do
    # first: it only makes those if that changes.
    waiting: list[dict] = []
    error: str | None
    # A failed job's error in parts, when it's one output's: the output as in progress, with the "reason" alone (error
    # names the output before it: "Voice failed for scene 1, Shot 2: …"), how many "more" failed, and whether the
    # "rest_made": the job left the output out, made everything else it could, and failed for it at its end. Such as
    # {"step": "voice", "scene": 1, "shot": "shot_02", "reason": "…", "more": 0, "rest_made": false}. None for a job
    # that didn't fail, one whose error isn't one output's (it couldn't be started, its worker stopped, something
    # went wrong in Mythra outside the making of one), and one that failed before this was recorded: error is all
    # those say.
    failure: dict | None = None
    worker: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None

    def covers(self, action: Action, needs_work: bool) -> bool:
        """Whether the job, unfinished, may still work on an output (needs_work: whether the output needs work now):
        what it runs, as far as the output needs it. A redo that names its outputs makes one only while the take it's to
        replace is in use, which this isn't given: JobQueue.leaves has those it won't make. But for that, it's covers()
        in client/src/lib/scene-board.ts, for the server, and for a job asked to cancel: the board counts that one only
        for what it's generating, since it starts nothing more (JobQueue.start_generation), and this counts all it runs
        until it ends. A scene run's look reads what's being generated before it reads the jobs, and only once
        (Worker._candidates), so an image that such a job started on another worker between the two, just before it was
        asked to cancel, is seen as coming only through this. (Worker._claim reads what's being generated again after
        the jobs, so there it's found as being made, unless it also ended in between.) Counting the job until it ends
        only makes a later job wait."""
        if _action_fields(action) in self.progress:
            return False
        target = action.target
        if self.kind == "change_take":
            # Its one output, whatever state it's in.
            return action == self.change_action()
        if self.kind == "generate_asset":
            return (
                action.step == self.step
                and target.asset_kind == self.asset_kind
                and target.asset_id == self.asset_id
                and target.image == self.asset_image
            )
        if self.kind == "make_film":
            # The film's outputs, as far as they need work; never a scene's.
            return target.is_project and needs_work
        if self.scene != target.scene:
            return False
        # A scene run makes everything of its scene that needs work (reference images are the project's, made by their
        # own jobs), but for the steps it was asked to leave out; a redo makes new takes even of what's done. One of a
        # step makes only the outputs it names, when it names some.
        if self.kind == "run_all":
            return needs_work and action.step not in self.without
        return (
            self.step == action.step
            and self.shot in (None, target.shot)
            and self.effect in (None, target.effect)
            and self.asset_id in (None, target.location)
            and (self.remake is None or self.remake.take_of(target.shot, target.effect) is not None)
            and (self.only is None or self.only.names(target.shot, target.effect, target.location))
            and (self.kind == "redo" or needs_work)
        )

    def change_action(self) -> Action:
        """The output a change_take job makes a new take of."""
        step = required(self.step, f"{self.kind} job {self.id} has no step")
        if self.scene is None:
            target = Target.for_asset(
                required(self.asset_kind, f"{self.kind} job {self.id} has no asset"),
                required(self.asset_id, f"{self.kind} job {self.id} has no asset"),
                self.asset_image,
            )
        else:
            target = Target(scene=self.scene, shot=self.shot, effect=self.effect, asset_kind=self.asset_kind,
                            asset_id=self.asset_id)
        return Action(step, target)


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
        location: str | None = None,
        without_picture: bool = False,
        remake: Remake | None = None,
        only: Only | None = None,
        user_id: int | None = None,
    ) -> Job:
        """Queue a run of one step (all its targets, one shot, one effect, or one of the scene's places, by its
        location), or of everything that can run.

        without_picture: whether a run of everything leaves out the shots' videos and what's made from them. Which
        steps those are is kept on the job as it's queued, so nothing that changes meanwhile has it make one.

        remake: which of the step's outputs a redo makes again, each only while it's as the person who asked saw it.
        Refused (SceneRunGoesOnError) while a run of everything in the scene isn't done: it would make, and pay for,
        what the new takes put out of date, which the person wasn't told of.

        only: which of the step's outputs a run is for, each only while it needs work, as the person who asked was
        shown them. One the run of everything makes meanwhile is left, so it isn't refused beside that.

        Only the arguments' shape is checked; whether the shot exists is up to the scene's script when the job runs.
        The API takes a shot, an effect and a place only as IDs (RunRequest), so none is longer than a job's row holds.
        """
        if kind == "run_all":
            if step is not None or shot is not None or effect is not None or location is not None:
                raise ValueError("run_all runs every step, so it takes no step, shot, effect or location")
        else:
            if without_picture:
                raise ValueError("Only a run of everything (run_all) can leave out the shots' picture")
            _check_target_args(step, shot, effect, location)
        if remake is not None:
            _check_remake(remake, kind, step, shot)
        if only is not None:
            _check_only(only, kind, step, shot, location)
        params = _params(without=list(from_picture())) if without_picture else {}
        if remake is not None:
            params |= _params(remake=remake)
        if only is not None:
            params |= _params(only=only)
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            # Locks the scene's row, so no run of it is queued between the look for one and this job.
            _require_scene(session, project_id, scene)
            if remake is not None and _scene_runs(session, project_id, scene):
                raise SceneRunGoesOnError(
                    f"Wait until the run of the {names().scene} is done: it would make, and pay for, what the new "
                    f"takes put out of date"
                )
            row = JobRow(project_id=project_id, scene_number=scene, kind=kind, step=step, shot=shot, effect=effect,
                         asset_kind=None if location is None else PLACE, asset_id=location, params=params,
                         user_id=user_id)
            return self._add(session, row)

    def enqueue_asset(
        self, project_id: str, kind: AssetKind, asset_id: str, image: str | None = None, *, user_id: int | None = None,
        step: str = "reference_image",
    ) -> Job:
        """Queue a new take of a bible entry's output: a reference image of a character, location or prop (its main
        image, or an extra one), or with step "set", a location's set. Whether the project's workflow makes sets is
        checked when it runs."""
        if step not in ("reference_image", "set"):
            raise ValueError(f"{step} isn't made for a bible entry")
        if step == "set" and (kind != "location" or image is not None):
            raise ValueError("A set is a location's, made from all its images")
        table = {"character": CharacterRow, "location": LocationRow, "prop": PropRow}.get(kind)
        if table is None:
            raise ValueError(f"Unknown asset kind {kind!r}; it's character, location or prop")
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            row = session.get(table, (project_id, asset_id))
            if row is None:
                raise ValueError(f"No {kind} {asset_id!r} in the bible")
            if step == "reference_image" and kind == "prop" and row.must_match:
                # Refused now: the run would fail anyway, and mark an uploaded image as failed.
                raise ValueError(must_match_message(row.name))
            if image is not None and image not in {extra["id"] for extra in row.extra_images}:
                raise ValueError(f"{row.name} has no image {image!r}")
            row = JobRow(project_id=project_id, kind="generate_asset", step=step, asset_kind=kind,
                         asset_id=asset_id, asset_image=image, user_id=user_id)
            return self._add(session, row)

    def enqueue_film(self, project_id: str, *, user_id: int | None = None) -> Job:
        """Queue a run that makes the whole film, its captions and its video, as far as they need work. Whether the
        project's workflow offers a film, and whether its scenes are put together, is checked before (see
        Pipeline.check_film_job) and again when it runs."""
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            return self._add(session, JobRow(project_id=project_id, kind="make_film", user_id=user_id))

    def enqueue_change(
        self,
        project_id: str,
        action: Action,
        take: int,
        change: str,
        *,
        references: Collection[TakeInput] = (),
        shots: list[str] | None = None,
        keep_as_rule: bool = False,
        if_current: bool = False,
        user_id: int | None = None,
    ) -> Job:
        """Queue a new take of an image, video or script output, changed from one of its takes as described, with the
        takes of other images given as references, or for a script, the shots it rewrites. The pipeline checks the
        output, the take and the rest first (Pipeline.change_action), and again when the job runs. Only a script's
        change can be made without words: it then keeps the shots to the project's rules, and fits them to the set the
        script was written before."""
        if action.step != "script":
            if not change.strip():
                raise ValueError("Describe the change to make")
            if shots is not None or keep_as_rule or if_current:
                raise ValueError("Only a script's change chooses shots, keeps a rule or depends on the take in use")
        target = action.target
        with self.sessions.begin() as session:
            _require_project(session, project_id)
            if target.scene is not None:
                _require_scene(session, project_id, target.scene)
            row = JobRow(
                project_id=project_id,
                scene_number=target.scene,
                kind="change_take",
                step=action.step,
                shot=target.shot,
                effect=target.effect,
                asset_kind=target.asset_kind,
                asset_id=target.asset_id,
                asset_image=target.image,
                params=_params(
                    take=take, change=change.strip(), references=list(references), shots=shots,
                    keep_as_rule=keep_as_rule, if_current=if_current,
                ),
                user_id=user_id,
            )
            return self._add(session, row)

    # Reading

    def get(self, job_id: int) -> Job:
        with self.sessions() as session:
            row = session.get(JobRow, job_id)
            if row is None:
                raise JobNotFoundError(f"No job {job_id}")
            return _jobs(session, [row])[0]

    def jobs(self, job_ids: Collection[int]) -> list[Job]:
        """The jobs with these IDs that exist, oldest first."""
        with self.sessions() as session:
            return _jobs(session, session.scalars(select(JobRow).where(JobRow.id.in_(job_ids)).order_by(JobRow.id)))

    def for_project(self, project_id: str, statuses: Collection[JobStatus] = ()) -> list[Job]:
        """A project's jobs, oldest first: those in one of statuses, or every one without any. Those of a scene in the
        trash aren't among them: they went with it, and are back if it's restored."""
        trashed = select(SceneRow.number).where(SceneRow.project_id == project_id, IN_TRASH)
        kept = or_(JobRow.scene_number.is_(None), JobRow.scene_number.not_in(trashed))
        with self.sessions() as session:
            query = select(JobRow).where(JobRow.project_id == project_id, kept).order_by(JobRow.id)
            if statuses:
                query = query.where(JobRow.status.in_(statuses))
            return _jobs(session, session.scalars(query))

    def failed_changes(self, job: Job) -> list[Job]:
        """The changes of takes a job was queued behind that failed since, oldest first, as long as the take in use is
        one from before that: the one the job wasn't to be made from (see Worker._claim). A change that failed at the
        very moment the job was queued counts as failed before it."""
        query = select(JobRow).where(
            JobRow.project_id == job.project_id,
            JobRow.status == "failed",
            JobRow.kind == "change_take",
            JobRow.id < job.id,
            # Both are the database's times.
            JobRow.finished_at > job.created_at,
        ).order_by(JobRow.id)
        with self.sessions() as session:
            return [change for change in _jobs(session, session.scalars(query)) if _left_as_it_was(session, change)]

    def unmade(self, job: Job) -> list[Action]:
        """The outputs named by the redos a job was queued behind (Job.remake) that those have ended without making
        since, as long as the take to be replaced is still in use: the job wasn't to be made from that one either (see
        Worker._claim). However they ended: failed, stopped, or succeeded, which one does that left out an output with
        another take in use at its turn, though the person has put back the one to be replaced since. Whoever stopped
        such a redo doesn't want what they'd asked for after it paid for from the takes there were. What they ask for
        once they've stopped it is made from those, also while it finishes what it was making (Job.stop_asked_at).

        A run that names its outputs (Job.only) isn't one of these: what it's for needs work, so while it isn't made,
        nothing is made from it anyway. It's only done otherwise once the person has uploaded or chosen a take, kept
        the one there is, or put back what that was made from, and then it's theirs to make things from."""
        query = select(JobRow).where(
            JobRow.project_id == job.project_id,
            JobRow.status.in_(FINISHED),
            JobRow.kind == "redo",
            JobRow.id < job.id,
            JobRow.finished_at > job.created_at,
        ).order_by(JobRow.id)
        with self.sessions() as session:
            ended = [
                each for each in _jobs(session, session.scalars(query))
                if each.stop_asked_at is None or each.stop_asked_at > job.created_at
            ]
            return [output for each in ended for output in _still_to_replace(session, each)]

    def leaves(self, jobs: Iterable[Job]) -> set[tuple[int, Action]]:
        """Of the outputs that jobs named to make again (Job.remake), those each won't make as things are, with the
        job's ID: it made them, or another take than the one to replace is in use. Those a run names (Job.only) need
        no such look: it makes one just when it needs work, which is all Job.covers goes by."""
        with self.sessions() as session:
            return {
                (job.id, output) for job in jobs if job.remake is not None
                for output in set(_named(job)) - set(_still_to_replace(session, job))
            }

    def generations(self, project_id: str) -> list[tuple[int, Action]]:
        """What the project's jobs are generating now, as (job ID, action), in the order they started."""
        with self.sessions() as session:
            query = select(GenerationRow).where(GenerationRow.project_id == project_id).order_by(GenerationRow.id)
            return [(row.job_id, _generation_action(row)) for row in session.scalars(query)]

    def ensure_editable(self, project_id: str, changes: Callable[[Action], bool] = lambda action: False) -> None:
        """Raise ProjectBusyError if an edit couldn't be saved beside what the project's jobs are generating now.

        Nothing can be while an exclusive step's output is (the script): its run saves the project and its scene whole,
        so an edit saved meanwhile would make that save fail and its paid output be lost. Nor can an edit of an output
        being generated, or deleting what holds it (changes says which outputs the edit changes or deletes): the run
        saves the output from the copy it loaded, which would undo the edit or clash with its take.

        Anything else can: a run saves only its output, and an edit of something it's made from leaves its take stale,
        as the edit would just after it. Queued jobs don't matter, since a job loads the project as it starts each
        target.
        """
        with self.sessions() as session:
            check_editable(session, project_id, changes)

    # Cancelling

    def request_cancel(self, job_id: int) -> Job:
        """Cancel a queued job, or ask a running one to stop once the targets it's working on finish. That one ends
        cancelled unless what it was making was all it had left (see Worker._left_undone). From the moment this
        returns, a running job starts nothing it hadn't started (see start_generation): the job returned is generating
        all it ever will."""
        with self.sessions.begin() as session:
            row = session.get(JobRow, job_id, with_for_update=True)
            if row is None:
                raise JobNotFoundError(f"No job {job_id}")
            if row.status in FINISHED:
                raise JobFinishedError(f"Job {job_id} already finished ({row.status})")
            _ask_to_stop(row)
            session.flush()
            session.refresh(row)
            job = _jobs(session, [row])[0]
        log_event(logger, logging.INFO, "job cancel requested", job=job_id, project=job.project_id, status=job.status)
        return job

    # Working, for workers

    def claim(self, worker: str) -> Job | None:
        """Start the oldest queued job, or None when none is queued."""
        self.mark_stale()
        query = select(JobRow).where(JobRow.status == "queued").order_by(JobRow.id).limit(1)
        query = query.with_for_update(skip_locked=True)
        with self.sessions.begin() as session:
            row = session.scalars(query).first()
            if row is None:
                return None
            row.status, row.worker = "running", worker
            row.started_at = row.heartbeat_at = func.now()
            session.flush()
            session.refresh(row)
            return _jobs(session, [row])[0]

    def heartbeat(self, job_ids: Collection[int]) -> None:
        """Say that a worker still runs these jobs. One whose row is locked just now is passed over until the next beat:
        waiting for it with the others' rows held could be waiting for a deletion that waits for one of those."""
        running = select(JobRow.id).where(JobRow.id.in_(job_ids), JobRow.status == "running")
        free = running.with_for_update(skip_locked=True)
        with self.sessions.begin() as session:
            session.execute(update(JobRow).where(JobRow.id.in_(free)).values(heartbeat_at=func.now()))

    def start_generation(self, job: Job, action: Action, limit: Limit | None, exclusive: bool) -> str | None:
        """Record that a running job starts generating an action's target, if it may now: None once it has, or why it
        has to wait.

        It waits while the target is being generated already, something exclusive is being generated in the project
        (anything, for an exclusive one), or its model's limit (None for what calls no model) has as many running
        as it takes at once, or has started as many as it takes in a minute. A limit per day isn't waited for: when
        it's used up, this raises DailyLimitError, saying when it frees up. Raises JobFinishedError if the job isn't
        running any more (its heartbeat went stale, say), and CancelRequestedError if it was asked to cancel: the job's
        row is locked here as request_cancel locks it, so of a start and a cancel one comes first, and the cancel's
        answer lists every target the job will still generate. Neither records anything or counts toward a limit.
        """
        with self.sessions.begin() as session:
            # Held until the transaction ends, so what's counted can't change before the row is added.
            session.execute(select(func.pg_advisory_xact_lock(GENERATIONS_LOCK)))
            # Read with the row locked, as request_cancel locks it, until this ends: a cancel that came first is seen
            # here, and one that comes now waits until the generation is recorded, so its answer lists it. After the
            # advisory lock, so the row is never held while this waits for another worker's start.
            locked = select(JobRow.status, JobRow.cancel_requested).where(JobRow.id == job.id).with_for_update()
            held = session.execute(locked).one_or_none()
            if held is None or held.status != "running":
                raise JobFinishedError(f"Job {job.id} isn't running ({None if held is None else held.status})")
            if held.cancel_requested:
                raise CancelRequestedError(f"Job {job.id} was asked to cancel, so it starts nothing more")
            in_project = list(session.scalars(select(GenerationRow).where(GenerationRow.project_id == job.project_id)))
            if any(_generation_action(row) == action for row in in_project):
                return "Another job is making it"
            alone = next((row for row in in_project if row.exclusive), None)
            project = names().project
            if alone is not None:
                made = step_label(alone.step)
                return f"Waits while the {made} is made, since nothing else in the {project} runs beside it"
            if exclusive and in_project:
                made = step_label(action.step)
                return f"The {made} runs alone in the {project}, so it waits for what's being made there"
            if limit is not None:
                reason = _limit_reason(session, limit)
                if reason is not None:
                    return reason
            target = action.target
            session.add(GenerationRow(
                job_id=job.id,
                project_id=job.project_id,
                scene_number=target.scene,
                step=action.step,
                shot=target.shot,
                effect=target.effect,
                asset_kind=target.asset_kind,
                asset_id=target.asset_id,
                asset_image=target.image,
                limit_key=None if limit is None else limit.key,
                exclusive=exclusive,
            ))
            if limit is not None and (limit.per_minute or limit.per_day):
                session.add(LimitUseRow(limit_key=limit.key))
                # Uses older than a day count against nothing any more.
                old = and_(LimitUseRow.limit_key == limit.key, LimitUseRow.used_at < func.now() - DAY)
                session.execute(delete(LimitUseRow).where(old))
            return None

    def set_waiting(self, job: Job, waits: Iterable[tuple[Action, str]]) -> None:
        """Record what a running job waits to start, each with why."""
        waiting = [{**_action_fields(action), "reason": reason} for action, reason in waits]
        with self.sessions.begin() as session:
            running = update(JobRow).where(JobRow.id == job.id, JobRow.status == "running")
            session.execute(running.values(waiting=waiting))

    def finish_generation(self, job: Job, action: Action, done: bool) -> None:
        """Record that a job stopped generating an action's target, which it finished when done (not when it failed)."""
        with self.sessions.begin() as session:
            matches = target_matches(GenerationRow, job.project_id, action.step, action.target)
            session.execute(delete(GenerationRow).where(GenerationRow.job_id == job.id, matches))
            if done:
                appended = JobRow.progress.op("||")(literal([_action_fields(action)], JSONB))
                session.execute(update(JobRow).where(JobRow.id == job.id).values(progress=appended))

    def finish(
        self, job_id: int, status: JobStatus, error: str | None = None, failed: FailedAt | None = None
    ) -> None:
        """End a job, a failed one with its error, and with the output it failed at where the error is one output's
        (Job.failure)."""
        if status not in FINISHED:
            raise ValueError(f"A job can't finish as {status!r}")
        failure = None if failed is None else {
            **_action_fields(failed.action),
            "reason": failed.reason,
            "more": failed.more,
            "rest_made": failed.rest_made,
        }
        with self.sessions.begin() as session:
            session.execute(
                update(JobRow)
                .where(JobRow.id == job_id)
                .values(status=status, error=error, failure=failure, finished_at=func.now(), waiting=[])
            )
            session.execute(delete(GenerationRow).where(GenerationRow.job_id == job_id))

    def mark_stale(self, now: datetime | None = None, max_age: timedelta = STALE_AFTER) -> list[int]:
        """Fail running jobs whose worker stopped updating their heartbeat, ending their generations; returns their
        IDs."""
        cutoff = (func.now() if now is None else now) - max_age
        with self.sessions.begin() as session:
            stale = session.execute(
                update(JobRow)
                .where(JobRow.status == "running", JobRow.heartbeat_at < cutoff)
                .values(
                    status="failed", error="The worker running this job stopped", finished_at=func.now(), waiting=[]
                )
                .returning(JobRow.id, JobRow.project_id, JobRow.worker)
            ).all()
            if stale:
                session.execute(delete(GenerationRow).where(GenerationRow.job_id.in_([row.id for row in stale])))
        for job_id, project_id, worker in stale:
            log_event(logger, logging.WARNING, "stale job failed", job=job_id, project=project_id, worker=worker)
        return [job_id for job_id, _, _ in stale]

    def _add(self, session: Session, row: JobRow) -> Job:
        session.add(row)
        session.flush()
        session.refresh(row)
        job = _jobs(session, [row])[0]
        log_event(logger, logging.INFO, "job queued", job=job.id, project=job.project_id, scene=job.scene,
                  kind=job.kind, step=job.step, shot=job.shot, effect=job.effect, asset=job.asset_id)
        return job


def check_editable(session: Session, project_id: str, changes: Callable[[Action], bool]) -> None:
    """JobQueue.ensure_editable in a transaction of the caller's. One that holds GENERATIONS_LOCK first knows that
    nothing it's to change starts being made until it ends."""
    query = select(GenerationRow).where(GenerationRow.project_id == project_id).order_by(GenerationRow.id)
    rows = list(session.scalars(query))
    alone = next((row for row in rows if row.exclusive), None)
    if alone is not None:
        raise ProjectBusyError(
            f"Job {alone.job_id} is making the {alone.step}, and nothing else can be changed until it's done"
        )
    changed = next((row for row in rows if changes(_generation_action(row))), None)
    if changed is not None:
        raise ProjectBusyError(
            f"Job {changed.job_id} is making the {changed.step} this changes; try again once it's done"
        )


def stop_jobs(session: Session, project_id: str, scene: int | None = None) -> None:
    """Cancel a project's queued jobs, or with scene, that scene's, and ask its running ones to stop, as request_cancel
    does with one, in a transaction of the caller's: nothing of them starts once it's committed (see
    JobQueue.start_generation)."""
    query = select(JobRow).where(JobRow.project_id == project_id, JobRow.status.not_in(FINISHED))
    if scene is not None:
        query = query.where(JobRow.scene_number == scene)
    for row in session.scalars(query.order_by(JobRow.id).with_for_update()):
        _ask_to_stop(row)


def _ask_to_stop(row: JobRow) -> None:
    """End a queued job as cancelled, or have a running one, whose row is locked, start nothing more, and keep when it
    was first asked to (Job.stop_asked_at)."""
    if row.status == "queued":
        row.status, row.finished_at = "cancelled", func.now()
    elif not row.cancel_requested:
        row.cancel_requested = True
        # By the database's clock, as every other time of a job's is.
        row.params = JobRow.params.op("||")(func.jsonb_build_object("stop_asked_at", func.now()))


def _check_target_args(
    step_name: str | None, shot: str | None, effect: str | None, location: str | None = None
) -> None:
    if step_name is None:
        raise ValueError("A step is needed")
    step = all_steps().get(step_name)
    if step is None:
        raise ValueError(f"Unknown step {step_name!r}; steps are {', '.join(all_steps())}")
    if step.SCOPE == "asset":
        raise ValueError(f"{step_name} is for bible assets; queue an asset job")
    if step.SCOPE == "project":
        raise ValueError(f"{step_name} is the whole {names().project}'s; queue a job that makes the film")
    if effect is not None and step.SCOPE != "effect":
        raise ValueError(f"{step_name} isn't per sound effect")
    if effect is not None and shot is None:
        raise ValueError("An effect needs its shot")
    if shot is not None and step.SCOPE in ("scene", "place"):
        raise ValueError(f"{step_name} isn't per shot")
    if location is not None and step.SCOPE != "place":
        raise ValueError(f"{step_name} isn't per place")


def _check_remake(remake: Remake, kind: JobKind, step_name: str | None, shot: str | None) -> None:
    """Refuse a remake that a job of its kind can't have, or that names an output its step doesn't make."""
    if kind != "redo":
        raise ValueError("Only a redo can name the outputs it makes again")
    if shot is not None:
        raise ValueError("A redo that names its outputs itself takes no shot or effect")
    for each in remake.outputs:
        _check_target_args(step_name, each.shot, each.effect)
        if each.effect is None and step_name is not None and all_steps()[step_name].SCOPE == "effect":
            raise ValueError(f"{step_name} is per sound effect, so each output it names needs its effect")


def _check_only(only: Only, kind: JobKind, step_name: str | None, shot: str | None, location: str | None) -> None:
    """Refuse an only that a job of its kind can't have, or that names an output its step doesn't make."""
    if kind != "run":
        raise ValueError("Only a run of a step can name the outputs it's for")
    if shot is not None or location is not None:
        raise ValueError("A run that names its outputs itself takes no shot, effect or location")
    for each in only.outputs:
        _check_target_args(step_name, each.shot, each.effect, each.location)
        scope = None if step_name is None else all_steps()[step_name].SCOPE
        if scope == "effect" and each.effect is None:
            raise ValueError(f"{step_name} is per sound effect, so each output it names needs its effect")
        if scope == "shot" and each.shot is None:
            raise ValueError(f"{step_name} is per shot, so each output it names needs its shot")


def _action_fields(action: Action) -> dict:
    """An action's step and the fields of its target that are set, as jobs store them."""
    return {"step": action.step, **{k: v for k, v in dataclasses.asdict(action.target).items() if v is not None}}


def _require_project(session: Session, project_id: str) -> None:
    """Raise ProjectNotFoundError unless the project is there. Its row stays locked until the job is queued, so one
    deleted at that moment has the job stopped with its others, or isn't there for it. It's the lock that adding the
    job takes (FOR KEY SHARE), only sooner: before the scene's, as a deletion takes the project before its scenes."""
    project_row(session, project_id, lock={"read": True, "key_share": True})


def _require_scene(session: Session, project_id: str, scene: int) -> None:
    """Raise SceneNotFoundError unless the scene is in its project. Its row stays locked until the job is queued, so a
    scene deleted at that moment has the job stopped with its others, or isn't there for it."""
    scene_row(session, project_id, scene, lock=True)


def _limit_reason(session: Session, limit: Limit) -> str | None:
    """Why a limit doesn't let another generation start now, or None when it does. Raises DailyLimitError when the
    last 24 hours used up its day."""
    if limit.per_day is not None:
        used, oldest = session.execute(
            select(func.count(), func.min(LimitUseRow.used_at))
            .where(LimitUseRow.limit_key == limit.key, LimitUseRow.used_at > func.now() - DAY)
        ).one()
        if used >= limit.per_day:
            # Rounded up, so it's never too early to try again.
            frees = (oldest + DAY + timedelta(seconds=59)).astimezone(UTC).replace(second=0, microsecond=0)
            raise DailyLimitError(
                f"{limit.key} takes {limit.per_day} a day, all used in the last 24 hours; more from "
                f"{frees:%Y-%m-%d %H:%M} UTC"
            )
    running = session.scalar(
        select(func.count()).select_from(GenerationRow).where(GenerationRow.limit_key == limit.key)
    )
    if (running or 0) >= limit.at_once:
        return f"Waits for {limit.key}, which runs {limit.at_once} at a time"
    if limit.per_minute is not None:
        started = session.scalar(
            select(func.count())
            .select_from(LimitUseRow)
            .where(LimitUseRow.limit_key == limit.key, LimitUseRow.used_at > func.now() - MINUTE)
        )
        if (started or 0) >= limit.per_minute:
            return f"Waits for {limit.key}, which starts {limit.per_minute} a minute"
    return None


def _generation_action(row: GenerationRow) -> Action:
    target = Target(
        scene=row.scene_number,
        shot=row.shot,
        effect=row.effect,
        asset_kind=None if row.asset_kind is None else asset_kind(row.asset_kind),
        asset_id=row.asset_id,
        image=row.asset_image,
    )
    return Action(row.step, target)


def _named(job: Job) -> list[Action]:
    """The outputs a redo names to make again (Job.remake); none for any other job."""
    if job.remake is None:
        return []
    step = required(job.step, f"{job.kind} job {job.id} has no step")
    return [Action(step, Target(scene=job.scene, shot=each.shot, effect=each.effect)) for each in job.remake.outputs]


def _still_to_replace(session: Session, job: Job) -> list[Action]:
    """Those of them the job hasn't made, whose take in use is still the one it's to replace."""
    if job.remake is None:
        return []
    slots = select(SlotRow.shot, SlotRow.effect, SlotRow.selected).where(
        SlotRow.project_id == job.project_id, SlotRow.scene_number == job.scene, SlotRow.step == job.step
    )
    in_use = {(slot.shot, slot.effect): slot.selected for slot in session.execute(slots)}
    takes: dict[tuple[str | None, str | None], int] = {
        (each.shot, each.effect): each.take for each in job.remake.outputs
    }
    return [
        output for output in _named(job)
        if _action_fields(output) not in job.progress
        and in_use.get(at := (output.target.shot, output.target.effect)) == takes[at]
    ]


def _scene_runs(session: Session, project_id: str, scene: int) -> bool:
    """Whether a run of everything in a scene is queued or goes on. One asked to cancel starts nothing more."""
    running = select(JobRow.id).where(
        JobRow.project_id == project_id, JobRow.scene_number == scene, JobRow.kind == "run_all",
        JobRow.status.not_in(FINISHED), JobRow.cancel_requested.is_(False),
    )
    return session.scalar(running.limit(1)) is not None


def _left_as_it_was(session: Session, change: Job) -> bool:
    """Whether the output of a change that failed still has a take from before that in use: not one made since (by a
    second change, a redo, by hand), nor the change's own, which its worker can stop just after making. False for an
    output deleted since, and for a change that was only to be made while its take was in use (if_current) once another
    is: whoever put that one in use had it to make things from."""
    action = change.change_action()
    in_use = and_(SlotRow.id == TakeRow.slot_id, SlotRow.selected == TakeRow.number)
    before = select(TakeRow.number).join(SlotRow, in_use).where(
        target_matches(SlotRow, change.project_id, action.step, action.target),
        TakeRow.created_at <= change.finished_at,
    )
    if change.if_current:
        before = before.where(TakeRow.number == change.take)
    return not change.progress and session.scalar(before) is not None


def _jobs(session: Session, rows: Iterable[JobRow]) -> list[Job]:
    """Jobs from their rows, with what they're generating now. The rows are read before the generations, and have to
    be: a job read as asked to cancel then lists everything it will still generate, since nothing of it starts once
    the cancel is in its row (start_generation), which is what the board goes by."""
    rows = list(rows)
    current: dict[int, list[dict]] = {row.id: [] for row in rows}
    exclusive: set[int] = set()
    query = select(GenerationRow).where(GenerationRow.job_id.in_(current)).order_by(GenerationRow.id)
    for generation in session.scalars(query):
        current[generation.job_id].append(_action_fields(_generation_action(generation)))
        if generation.exclusive:
            exclusive.add(generation.job_id)
    return [_job(row, current[row.id], row.id in exclusive) for row in rows]


def _params(**values: object) -> dict:
    """A job's params as its row keeps them, as JSON: each is one of Job's fields."""
    unknown = values.keys() - Job.model_fields.keys()
    if unknown:
        raise TypeError(f"Job has no field {', '.join(sorted(unknown))} to keep as a param")
    return {name: _json(value) for name, value in values.items()}


def _json(value: object) -> object:
    if isinstance(value, Record):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_json(each) for each in value]
    return value


def _job(row: JobRow, current: list[dict], exclusive: bool) -> Job:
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
        **row.params,
        user_id=row.user_id,
        status=row.status,
        cancel_requested=row.cancel_requested,
        progress=row.progress,
        current=current,
        exclusive=exclusive,
        waiting=row.waiting,
        error=row.error,
        failure=row.failure,
        worker=row.worker,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        heartbeat_at=row.heartbeat_at,
    ))
