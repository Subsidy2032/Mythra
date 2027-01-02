"""A public demo (docs/demo.md): anyone can try Mythra as a guest, on the mock models alone, without the settings page.

MYTHRA_DEMO turns it on (compose.demo.yaml sets it). Then:

- only the mock platform's models run (BaseClient.use_platforms); the others are listed, saying they're not in the demo;
- the settings and the orphaned media routes are left out (DEPLOYMENT_ONLY in server/api/routes/);
- "Try the demo" starts a guest (start_guest), who sees only their own projects and may use what server/demo.toml says;
- the workers delete expired guests with everything they made (sweep_guests).

    demo = load_demo()
    login = start_guest(users, demo, throttle, address, now)
"""

import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from pydantic import Field
from sqlalchemy import func, select

from server.auth.users import Login, UserStore
from server.config_files import read_toml, validate
from server.logs import log_event
from server.paths import DEMO_FILE
from server.production.jobs import JobFinishedError, JobQueue
from server.production.models import Record
from server.production.pipeline import Pipeline
from server.production.store import ORPHAN_MIN_AGE, ProjectNotFoundError

logger = logging.getLogger(__name__)

# The only platform whose models run in a demo, and what a model of another one says instead.
DEMO_PLATFORMS = frozenset({"mock"})
NOT_IN_DEMO = "Not in this demo: only the mock models run here"
# The Postgres advisory lock a sweep holds, so two workers don't sweep at once.
SWEEP_LOCK = 0x6D797468  # "myth"
# How long the guests an address started count against it.
ADDRESS_WINDOW_SECONDS = 3600
# The most hours a guest can last: a year. A guest is a visitor trying the demo, and a year is far more than that
# takes. The limit also keeps a guest's end a date that can be made: a file with hours past the year 9999 would load,
# and then every guest's start would fail.
MAX_GUEST_HOURS = 365 * 24

Positive = Annotated[int, Field(strict=True, ge=1)]
GuestHours = Annotated[int, Field(strict=True, ge=1, le=MAX_GUEST_HOURS)]


class DemoConfigError(ValueError):
    """server/demo.toml is invalid."""


class DemoLimitError(ValueError):
    """A guest asked for more than the demo allows them (a project, a scene, room for an upload, a project ID of their
    own choosing)."""


class DemoFullError(Exception):
    """As many guests as the demo allows are trying it now."""


class TooManyGuestsError(Exception):
    """One address started as many guests as it may in an hour."""


class Demo(Record):
    """What a guest may use, and for how long, and where to get Mythra to run it yourself (server/demo.toml)."""

    source_url: Annotated[str, Field(pattern=r"^https://\S+$")]
    guest_hours: GuestHours
    max_guests: Positive
    guests_per_address_per_hour: Positive
    max_projects: Positive
    max_scenes: Positive
    max_project_mb: Positive

    @property
    def guest_lifetime(self) -> timedelta:
        return timedelta(hours=self.guest_hours)

    @property
    def max_project_bytes(self) -> int:
        return self.max_project_mb * 1024 * 1024


def load_demo(path: Path = DEMO_FILE) -> Demo:
    data = read_toml(path, DemoConfigError)
    try:
        return validate(Demo, data, DemoConfigError)
    except DemoConfigError as error:
        raise DemoConfigError(f"{path.name}: {error}") from error


class GuestThrottle:
    """How many guests each address started in the last hour, kept in this process's memory only, so an address is
    never stored. The API runs one process; each would count on its own."""

    def __init__(self, per_hour: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_hour = per_hour
        self._clock = clock
        self._started: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def take(self, address: str) -> None:
        """Count a guest started from address, raising TooManyGuestsError if it already started per_hour of them."""
        now = self._clock()
        with self._lock:
            # Forget what's past the window everywhere, so the memory stays as small as the last hour's visitors.
            for each in list(self._started):
                times = self._started[each]
                while times and times[0] <= now - ADDRESS_WINDOW_SECONDS:
                    times.popleft()
                if not times:
                    del self._started[each]
            times = self._started.setdefault(address, deque())
            if len(times) >= self.per_hour:
                raise TooManyGuestsError(
                    "Too many demos were started from your address in the last hour. Try again later."
                )
            times.append(now)


def start_guest(users: UserStore, demo: Demo, throttle: GuestThrottle, address: str | None, now: datetime) -> Login:
    """A new guest, logged in until their time is up. address: the visitor's, as the client saw it (None if it
    couldn't tell, when only the demo's room is checked)."""
    if users.count_guests(now) >= demo.max_guests:
        raise DemoFullError("The demo is full right now. Try again later.")
    if address:
        throttle.take(address)
    login = users.create_guest(now + demo.guest_lifetime)
    log_event(logger, logging.INFO, "guest started", username=login.user.username)
    return login


def guest_id_suffix() -> str:
    """What a guest's project ID ends with, so guests' titles never clash (replaced in tests)."""
    return secrets.token_hex(3)


def sweep_guests(pipeline: Pipeline, users: UserStore, queue: JobQueue, now: datetime) -> list[str]:
    """Delete the guests whose time is up, with their projects (rows and media files), and the media files no take
    points to any more (the demo has no route for them). A guest's unfinished jobs are cancelled first; one with a job
    still running is left for a later sweep, since a running job's model call can't be stopped. Returns the usernames
    of the guests deleted; nothing when another worker is sweeping."""
    deleted: list[str] = []
    with pipeline.store.sessions() as session, session.begin():
        if not session.scalar(select(func.pg_try_advisory_xact_lock(SWEEP_LOCK))):
            return deleted
        for guest in users.expired_guests(now):
            projects = pipeline.store.project_ids(owner_id=guest.id)
            running = False
            for job in (job for project in projects for job in queue.for_project(project, ("queued", "running"))):
                # A queued job is cancelled at once; a running one stops after what it's making now. One may finish
                # meanwhile.
                with suppress(JobFinishedError):
                    running |= queue.request_cancel(job.id).status == "running"
            if running:
                continue
            for project in projects:
                # The first deletes a guest's project for good; the second is for one that was in the trash already,
                # whose deletion was cut short.
                for delete in (pipeline.delete_project, pipeline.delete_project_for_good):
                    with suppress(ProjectNotFoundError):
                        delete(project)
            users.delete_guest(guest.id)
            deleted.append(guest.username)
        pipeline.store.delete_orphaned_media(ORPHAN_MIN_AGE)
    if deleted:
        log_event(logger, logging.INFO, "expired guests deleted", count=len(deleted))
    return deleted
