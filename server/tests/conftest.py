"""Shared test helpers: the test database, and a fake "kit" platform whose clients return controllable outputs."""

import http.client
import io
import json
import logging
import struct
import threading
import time
import urllib.error
import wave
import zlib
from collections.abc import Callable, Collection, Iterator
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from types import SimpleNamespace
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import Connection, delete, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from server.api.app import create_app
from server.api.deps import UNSTORABLE_TEXT
from server.auth.users import UserStore
from server.catalog_sync import sync_catalog
from server.clients import base_client, rate_limits
from server.clients.api_keys import NoKeys, StaticKeys
from server.clients.base_client import BaseClient
from server.clients.byteplus_client import modelark_api
from server.clients.errors import ProviderError, RateLimit
from server.clients.kling_client import kling_api
from server.clients.local_client import ollama_text
from server.clients.local_client.local_text_client import TAGS
from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_image_client import MockImageClient
from server.clients.mock_client.mock_mp4 import frame_size, mp3_seconds, mp4, mp4_shape, panning, talking
from server.clients.openai_client import openai_text_client
from server.clients.openrouter_client import openrouter_api
from server.clients.payloads import AudioOutput, LipSyncInput, TextInput, VideoInput, Voice
from server.clients.sync_client import sync_api
from server.clients.voices import VoiceCloning, Voices
from server.config import get_settings
from server.constants.ai_platforms import Model, ModelType, Platform
from server.costs.prices import Prices
from server.db.engine import make_engine, make_session_factory
from server.db.tables import ChargeRow, DeletedProjectRow, LimitUseRow, ModelRow, PlatformRow, ProjectRow
from server.deployment.keys import ApiKeyStore
from server.logs import ROOT_LOGGER
from server.paths import ALEMBIC_INI_FILE
from server.production import speaker_faces
from server.production.jobs import Job, JobQueue
from server.production.limits import Limits
from server.production.media import MediaStore
from server.production.pipeline import STEPS_BY_NAME, Pipeline
from server.production.store import ProjectStore
from server.production.worker import Worker

# The secret key tests encrypt providers' API keys with: fixed, so nothing depends on a file.
TEST_SECRET = Fernet(b"bXl0aHJhLXRlc3Qtc2VjcmV0LWtleS0zMi1ieXRlcyE=")


@pytest.fixture(autouse=True)
def no_api_keys(monkeypatch):
    """No platform has an API key unless a test gives one (use_api_keys), and whatever a test's app sets as the key
    source, or as the platforms it runs (a demo's, and why the others don't run), is put back afterwards."""
    monkeypatch.setattr(BaseClient, "_key_source", NoKeys())
    monkeypatch.setattr(BaseClient, "_runs", None)
    monkeypatch.setattr(BaseClient, "_not_run_reason", "")


@pytest.fixture(autouse=True)
def missing_libraries(monkeypatch):
    """Every client's libraries count as installed, whatever this image has (GitHub Actions' has no GPU extras, a
    developer's may), so tests run the same everywhere; a test adds a module's name to the set this returns to make it
    missing."""
    missing: set[str] = set()
    monkeypatch.setattr(base_client, "_importable", lambda name: name not in missing)
    return missing


@pytest.fixture(autouse=True)
def ollama(monkeypatch):
    """Ollama counts as answering, with every local text model pulled, and isn't asked: the stack's own may be within
    reach of the tests, or not. A test sets pulled to the tags it has instead, or to None for no Ollama."""
    fake = SimpleNamespace(pulled=frozenset(TAGS.values()))
    monkeypatch.setattr(ollama_text, "pulled", lambda: fake.pulled)
    return fake


def use_api_keys(monkeypatch, **keys: str) -> None:
    """Give the platforms these API keys (by platform name), for the rest of the test; none for none."""
    monkeypatch.setattr(BaseClient, "_key_source", StaticKeys(keys))


@pytest.fixture(autouse=True)
def restore_server_logger():
    """configure_logging() changes the server logger; put it back so later tests (and caplog) see its records."""
    server_logger = logging.getLogger(ROOT_LOGGER)
    handlers, level, propagate = server_logger.handlers[:], server_logger.level, server_logger.propagate
    yield
    server_logger.handlers, server_logger.level, server_logger.propagate = handlers, level, propagate


@pytest.fixture(autouse=True)
def found_speakers(monkeypatch):
    """Lip sync finds the speaker by the faces in the video, which the fake platforms' pictures (plain colours) don't
    have, so the speaker is found in the middle of every frame instead (half its width and height), or of an image.
    Each call is recorded (media, speaker, others, mark, video), so a test can check what lip sync looked for; set
    finding to a function of the call that returns what's found instead (None for a mark on no face)."""
    fake = SimpleNamespace(calls=[], finding=None)

    def find_speaker(media, speaker=(), others=(), *, mark=None, video=True, frames=None):
        call = SimpleNamespace(media=media, speaker=list(speaker), others=[list(each) for each in others], mark=mark,
                               video=video)
        fake.calls.append(call)
        if fake.finding is not None:
            return fake.finding(call)
        if video:
            seconds, width, height = mp4_shape(media) or (0.0, *frame_size(None))
            count = max(1, round(seconds * 24)) if frames is None else frames
        else:
            # A PNG's size is in its header.
            width, height = struct.unpack(">II", media[16:24])
            count = 1
        middle = (width // 4, height // 4, width * 3 // 4, height * 3 // 4)
        return speaker_faces.Found([middle] * count, width, height)

    monkeypatch.setattr(speaker_faces, "find_speaker", find_speaker)
    return fake


@pytest.fixture(autouse=True)
def found_characters(monkeypatch):
    """A cropped shot's keyframe is placed around its characters' faces on the keyframe it's cropped from, which the
    fake platforms' pictures don't have, so each character looked for is found in the middle of the picture instead,
    as a face a tenth of its height. Each call is recorded (image, looked_for, others), so a test can check who was
    looked for; set boxes to the faces found instead, by character ID, in pixels (left, top, right, bottom)."""
    fake = SimpleNamespace(calls=[], boxes=None)

    def find_characters(image, looked_for, others=()):
        fake.calls.append(SimpleNamespace(image=image, looked_for={key: list(each) for key, each in looked_for.items()},
                                          others=[list(each) for each in others]))
        width, height = struct.unpack(">II", image[16:24])
        size = height // 10
        middle = ((width - size) // 2, (height - size) // 2, (width + size) // 2, (height + size) // 2)
        boxes = {character: middle for character in looked_for} if fake.boxes is None else dict(fake.boxes)
        return speaker_faces.Seen(boxes, width, height)

    monkeypatch.setattr(speaker_faces, "find_characters", find_characters)
    return fake


def alembic_config(connection: Connection) -> Config:
    """Alembic configuration that runs migrations on the given connection."""
    config = Config(ALEMBIC_INI_FILE)
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="session")
def db_engine():
    """The test database, migrated to the latest schema and with the clients' catalog, once per test session."""
    url = get_settings().test_database_url()
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            command.upgrade(alembic_config(connection), "head")
    except OperationalError as error:
        location = url.render_as_string(hide_password=True)
        pytest.fail(f"Can't reach the test database at {location}. Start it with `docker compose up -d`.\n{error}",
                    pytrace=False)
    sync_catalog(make_session_factory(engine))
    yield engine
    engine.dispose()


@pytest.fixture
def db_sessions(db_engine):
    """Database sessions whose changes are all rolled back when the test ends."""
    with db_engine.connect() as connection:
        transaction = connection.begin()
        yield sessionmaker(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        transaction.rollback()


@pytest.fixture
def statements(db_engine):
    """Every statement the database is sent, in order, but the savepoints that begin and end a session (their names
    count up)."""
    sent = []

    def note(connection, cursor, statement, parameters, context, executemany):
        if "SAVEPOINT" not in statement:
            sent.append(statement)

    event.listen(db_engine, "before_cursor_execute", note)
    yield sent
    event.remove(db_engine, "before_cursor_execute", note)


@pytest.fixture
def store(db_sessions, tmp_path):
    return ProjectStore(db_sessions, MediaStore(tmp_path / "media"))


KIT_PLATFORM = "kit"
KIT_VOICE = "kit-voice"
# What the kit speech model offers; the first is the platform's default voice.
KIT_VOICES = [
    Voice(KIT_VOICE, "Kit", "A plain test voice"),
    Voice("kit-deep", "Deep", "A low older voice", sample_url="https://voices.example/kit-deep.mp3"),
    Voice("kit-bright", "Bright", "A light young voice"),
]
# The first model of each type is the one projects in tests use.
KIT_MODELS = [
    Model(KIT_PLATFORM, "kit-text", ModelType.TEXT),
    Model(KIT_PLATFORM, "kit-image", ModelType.IMAGE, max_reference_images=4, aspect_ratios=("16:9", "1:1"),
          supports_seed=True),
    Model(KIT_PLATFORM, "kit-video", ModelType.VIDEO, max_reference_images=2, supports_first_frame=True,
          supports_references_with_first_frame=True, supports_last_frame=True, clip_seconds=(4, 8),
          max_change_seconds=8, aspect_ratios=("16:9", "1:1"),
          supports_sound=True, max_voices=2),
    Model(KIT_PLATFORM, "kit-video-basic", ModelType.VIDEO, clip_seconds=(10,), aspect_ratios=("16:9",)),
    Model(KIT_PLATFORM, "kit-video-unknown", ModelType.VIDEO, aspect_ratios=("16:9",)),
    Model(KIT_PLATFORM, "kit-speech", ModelType.SPEECH, supports_voice_cloning=True, supports_delivery=True),
    Model(KIT_PLATFORM, "kit-music", ModelType.MUSIC, max_seconds=300),
    Model(KIT_PLATFORM, "kit-sound", ModelType.SOUND, max_seconds=10),
    Model(KIT_PLATFORM, "kit-lipsync", ModelType.LIPSYNC),
]


def shot(visual="A shot", *, characters=(), location=None, line="", speaker=None, line_kind="narration", **extra):
    return {
        "visual": visual,
        "characters": list(characters),
        "location": location,
        "line": line,
        "speaker": speaker,
        "line_kind": line_kind,
        **extra,
    }


def script_dict(shots=None, *, summary="The hero arrives in town.", music_needed=False, new_characters=None,
                new_locations=None, ambience=None):
    return {
        "summary": summary,
        "music": {"needed": music_needed, "description": "Soft strings" if music_needed else ""},
        "ambience": {"needed": ambience is not None, "description": ambience or ""},
        "new_characters": new_characters if new_characters is not None else [
            {"id": "hero", "name": "Hero", "description": "A tired traveller"},
        ],
        "new_locations": new_locations if new_locations is not None else [
            {"id": "town", "name": "Town", "description": "A dusty town square"},
        ],
        "shots": shots if shots is not None else [
            shot("The town at dawn", location="town", line="Nobody expected him back.", line_kind="narration"),
            shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
                 line_kind="dialogue"),
        ],
    }


def wav(seconds: float = 2.0) -> bytes:
    """A silent mono WAV file, made here so the tests need no audio fixtures."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0\0" * int(8000 * seconds))
    return buffer.getvalue()


def kit_mp3(label: str, seconds: float) -> bytes:
    """A silent MP3 that starts with an ID3 tag holding label as its title, so each request makes its own file and
    a test can tell which one it got, while it still plays and mixes like a model's."""

    def syncsafe(size: int) -> bytes:
        return bytes(size >> shift & 0x7F for shift in (21, 14, 7, 0))

    # ID3v2.4, whose text encoding 3 is UTF-8.
    text = b"\x03" + label.encode()
    frame = b"TIT2" + syncsafe(len(text)) + b"\0\0" + text
    return b"ID3\x04\0\0" + syncsafe(len(frame)) + frame + silent_mp3(seconds).data


def kit_png(label: str) -> bytes:
    """A small PNG that holds label as its title, so a test can tell which picture it got, while it still opens like
    one a user uploads."""
    png = MockImageClient.OUTPUTS[0]
    title = b"tEXtTitle\0" + label.encode()
    chunk = struct.pack(">I", len(title) - 4) + title + struct.pack(">I", zlib.crc32(title))
    # After the signature and the header chunk, which comes first in every PNG.
    return png[:33] + chunk + png[33:]


def kit_video(request: VideoInput) -> bytes:
    """A real MP4 as long as asked for, so a scene made on the kit platform can be assembled; with a (silent)
    soundtrack when it's asked for one."""
    width, height = frame_size(request.aspect_ratio)
    sound = silent_mp3(request.duration_seconds).data if request.sound is not None else None
    return mp4(width, height, KIT_VIDEO_COLOR, panning(width, height, request.duration_seconds), sound)


def kit_lipsync(request: LipSyncInput) -> bytes:
    """A real MP4 the length and size of the video (a stand-in's when it isn't one), with the voice as its sound."""
    seconds, width, height = mp4_shape(request.video) or (4.0, *frame_size(None))
    voice = mp3_seconds(request.audio)
    squares = talking(width, height, seconds, voice if voice is not None else seconds)
    return mp4(width, height, KIT_LIPSYNC_COLOR, squares, request.audio)


KIT_VIDEO_COLOR = (40, 90, 200)
KIT_LIPSYNC_COLOR = (200, 120, 40)

DEFAULT_OUTPUTS: dict[ModelType, Callable[[Any], Any]] = {
    ModelType.TEXT: lambda prompt: json.dumps(script_dict()),
    ModelType.IMAGE: lambda request: f"image: {request.prompt[:20]}".encode(),
    ModelType.VIDEO: kit_video,
    # 3 s exactly, for timings that are easy to check; the file is a few milliseconds longer.
    ModelType.SPEECH: lambda request: AudioOutput(kit_mp3(f"speech: {request.text}", 3.0), 3.0),
    ModelType.MUSIC: lambda request: kit_mp3(f"music: {request.duration_seconds}s", request.duration_seconds),
    ModelType.LIPSYNC: kit_lipsync,
    ModelType.SOUND: lambda request: kit_mp3(
        f"sound: {request.prompt[:20]} {request.duration_seconds}s", request.duration_seconds
    ),
}


class Kit:
    """Records every kit client call; tests set handlers to control a model type's output."""

    def __init__(self) -> None:
        self.calls: list[tuple[ModelType, Any]] = []
        self.handlers: dict[ModelType, Callable[[Any], Any]] = {}
        # The name and recording of every voice cloned.
        self.clones: list[tuple[str, bytes]] = []
        # Whether each text call asked the model to reason first.
        self.reasoning: list[bool] = []
        # The seed of every call, by model type: None when the model was given none.
        self.seeds: list[tuple[ModelType, int | None]] = []

    def calls_of(self, model_type: ModelType) -> list[Any]:
        return [request for called_type, request in self.calls if called_type is model_type]

    def reset(self) -> None:
        self.calls.clear()
        self.handlers.clear()
        self.clones.clear()
        self.seeds.clear()
        self.reasoning.clear()


KIT = Kit()


class Recording:
    """Client behavior shared by the kit platforms: record the call, then return the handler's output."""

    model_type: ModelType

    @classmethod
    def lists(cls, model_id: str) -> bool:
        """The kit clients declare no MODELS, which would put them in every sync of the catalog: tests add the kit's
        models to the catalog themselves, some of their own too, so every one counts as listed."""
        return True

    def generate(self, input_data: Any, seed: int | None = None) -> Any:
        KIT.calls.append((self.model_type, input_data))
        KIT.seeds.append((self.model_type, seed))
        return KIT.handlers.get(self.model_type, DEFAULT_OUTPUTS[self.model_type])(input_data)


class KitClient(Recording, BaseClient[Any, Any], platform=KIT_PLATFORM):
    pass


# A second speech platform, without a default voice.
QUIET_PLATFORM = "kit-quiet"
QUIET_SPEECH = Model(QUIET_PLATFORM, "kit-quiet-speech", ModelType.SPEECH)


class QuietSpeechClient(
    Recording, BaseClient[Any, Any], Voices, platform=QUIET_PLATFORM, model_type=ModelType.SPEECH
):
    def voices(self) -> list[Voice]:
        return [Voice("hush", "Hush", "A whisper")]


class KitTextClient(KitClient, model_type=ModelType.TEXT):
    """Records and hands handlers the prompt, as the tests write them; whether it asked for reasoning goes apart."""

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        KIT.reasoning.append(input_data.reasoning)
        return super().generate(input_data.prompt, seed)


class KitImageClient(KitClient, model_type=ModelType.IMAGE):
    pass


class KitVideoClient(KitClient, Voices, model_type=ModelType.VIDEO):
    """The kit's voices are its platform's, which its video model speaks in too."""

    def voices(self) -> list[Voice]:
        return KIT_VOICES


class KitSpeechClient(KitClient, Voices, VoiceCloning, model_type=ModelType.SPEECH):
    def voices(self) -> list[Voice]:
        return KIT_VOICES

    def clone_voice(self, name: str, recording: bytes) -> Voice:
        KIT.clones.append((name, recording))
        return Voice(f"kit-clone-{len(KIT.clones)}", name)


class KitMusicClient(KitClient, model_type=ModelType.MUSIC):
    pass


class KitLipSyncClient(KitClient, model_type=ModelType.LIPSYNC):
    pass


class KitSoundClient(KitClient, model_type=ModelType.SOUND):
    pass


@pytest.fixture
def kit():
    KIT.reset()
    yield KIT
    KIT.reset()


# Prices for the kit platform, for tests about costs: per use, at rates easy to add up.
KIT_PRICES = {
    "platforms": {"kit": {"billing": "per_use"}, "mock": {"billing": "fake"}},
    "models": {
        "kit/kit-text": {"input_tokens": 0.001, "output_tokens": 0.002},
        "kit/kit-image": {"images": 0.04},
        "kit/kit-video": {"seconds": 0.1},
        "kit/kit-speech": {"characters": 0.001},
        "kit/kit-music": {"seconds": 0.01},
        "kit/kit-sound": {"seconds": 0.01},
        "kit/kit-lipsync": {"seconds": 0.05},
    },
}


@pytest.fixture
def keys(db_sessions):
    """Providers' API keys, encrypted with TEST_SECRET."""
    return ApiKeyStore(db_sessions, TEST_SECRET)


@pytest.fixture
def pipeline(store, keys):
    return Pipeline(store, keys=keys)


@pytest.fixture
def priced(store, keys):
    """A pipeline whose kit models have prices (KIT_PRICES)."""
    return Pipeline(store, prices=Prices.parse(KIT_PRICES), keys=keys)


@pytest.fixture
def queue(db_sessions):
    return JobQueue(db_sessions)


@pytest.fixture
def users(db_sessions):
    return UserStore(db_sessions)


@pytest.fixture
def client(pipeline, queue, users):
    """An API client logged in as a user who chose their own password, so every route is allowed."""
    users.create_user("tester", "tester-password")
    with TestClient(create_app(pipeline, queue, users)) as client:
        client.headers["Authorization"] = f"Bearer {users.login('tester', 'tester-password').token}"
        yield client


@pytest.fixture
def worker(pipeline, queue):
    """A worker that tests drive with run_once(). It runs one generation at a time, in the order a step's targets
    come, so what jobs do is as repeatable as running the steps directly."""
    return Worker(pipeline, queue, name="test-worker", threads=1, limits=Limits.parse({}))


class Clock:
    """A clock that moves only when it's slept on, so what waits is tested without waiting."""

    def __init__(self) -> None:
        self.now = 0.0
        # Every wait, in seconds, in order.
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        """The time of day: Friday 25 December 2026, noon UTC, when the clock starts."""
        return 1798200000.0 + self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    """A clock the clients that wait for a submitted task, or for a rate limit, go by."""
    clock = Clock()
    for module in (rate_limits, kling_api, modelark_api, openrouter_api, sync_api, openai_text_client):
        monkeypatch.setattr(module, "time", clock)
    return clock


class ClockedWorker(Worker):
    """A worker that waits for a rate limit by a Clock, which moves a second each time the worker has nothing running to
    wait for; while_waiting is called before it does, for a test to look or act while the job waits."""

    def __init__(self, pipeline, queue, clock: Clock, *, threads=1, limits=None) -> None:
        super().__init__(pipeline, queue, name="test-worker", threads=threads, limits=Limits.parse(limits or {}),
                         clock=clock.monotonic)
        self.clock = clock
        self.while_waiting: Callable[[], object] = lambda: None

    def run_job(self) -> Job:
        """Run the next job to the end, as run_once does, when there is one."""
        job = self.run_once()
        assert job is not None, "No job is queued"
        return job

    def wait(self, timeout: float | None) -> None:
        if timeout is None:
            super().wait(None)
            return
        self.while_waiting()
        self.clock.sleep(1.0)


class UnwaitingWorker(ClockedWorker):
    """A worker for jobs that never have to wait while nothing is being made: one that does fails its test, which would
    otherwise go on for ever."""

    def __init__(self, pipeline, queue, *, limits=None) -> None:
        super().__init__(pipeline, queue, Clock(), limits=limits)
        self.while_waiting = lambda: pytest.fail("The job waits, though nothing is being made")


@pytest.fixture
def unwaiting_worker(pipeline, queue):
    return UnwaitingWorker(pipeline, queue)


def cancel_once_nothing_more_can_run(monkeypatch, pipeline, queue, job: Job) -> None:
    """Ask a scene run to cancel while it makes the last output it can: as soon as one of its targets is made and
    nothing more of its scene can run (Pipeline.next_actions), which is before the worker hears that the target is
    done. A kit handler can't ask then, since the last outputs (the captions, the scene put together) call no model."""
    run_target = pipeline.run_target

    def run_then_cancel(project_id, scene, action, **kwargs):
        made = run_target(project_id, scene, action, **kwargs)
        if not pipeline.next_actions(project_id, scene):
            queue.request_cancel(job.id)
        return made

    monkeypatch.setattr(pipeline, "run_target", run_then_cancel)


def stop_after_the_look(monkeypatch, queue, jobs: Collection[Job], then: Callable[[], object] = lambda: None) -> None:
    """Ask jobs to cancel in the middle of a worker's next pass: just after it has read the jobs it holds
    (Worker._refresh), so what it starts in the rest of that pass goes by a read from before the cancel. then is called
    once the cancels have answered, for what the person does next."""
    read = queue.jobs

    def read_then_stop(job_ids):
        monkeypatch.setattr(queue, "jobs", read)
        held = read(job_ids)
        for job in jobs:
            queue.request_cancel(job.id)
        then()
        return held

    monkeypatch.setattr(queue, "jobs", read_then_stop)


def asked_for_a_login(statements, client) -> list[str]:
    """All that the database is asked for a request that's refused once its user is known: who's logged in, as it is
    for /auth/me."""
    statements.clear()
    assert client.get("/auth/me").status_code == 200
    login = list(statements)
    assert len(login) == 1
    return login


def not_storable(*place: str | int) -> list[dict]:
    """The problem a request is refused with for text the database can't hold (a 422's detail): where the text is,
    and not what it is."""
    return [{"type": "text_not_storable", "loc": list(place), "msg": UNSTORABLE_TEXT}]


def after_lead(message: str) -> str:
    """What a job that made the rest says of what it left out, as it reads after "Everything else it could make is
    made, but ": its step's label is within a sentence there, so in lower case."""
    return message[0].lower() + message[1:]


def rate_limited(retry_after: float | None = None, *, nothing_made: bool = True) -> ProviderError:
    """The error of a kit model whose provider refused it for asking too often, saying to wait retry_after seconds."""
    return ProviderError("busy", "HTTP 429: slow down", provider="Kit", rate_limit=RateLimit(retry_after, nothing_made))


class Answer(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    headers = Message()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


class CutOffAnswer(Answer):
    """One whose connection drops partway through its body, as http.client says so."""

    def read(self, *args):
        raise http.client.IncompleteRead(b'{"code"', 100)


# What a provider writes in its refusals, which mustn't be told or logged while it's asked again.
PROVIDERS_WORDS = "upstream pod kx-7 is down"


def http_error(status: int, body: io.BytesIO | None = None) -> urllib.error.HTTPError:
    """A refusal with an HTTP status, as urlopen raises it, with a body in the provider's own words unless given one."""
    said = {"message": PROVIDERS_WORDS, "error": {"message": PROVIDERS_WORDS}}
    return urllib.error.HTTPError("https://provider.example/?sig=secret", status, PROVIDERS_WORDS, Message(),
                                  body or Answer(json.dumps(said).encode()))


# The ways a request can fail that pass by themselves, by name: each makes what urlopen raises or returns, a new one
# each time, since an answer is read once.
PASSING: dict[str, Callable[[], Exception | Answer]] = {
    **{f"HTTP {status}": lambda status=status: http_error(status) for status in (408, 500, 502, 503, 504, 524)},
    "a refusal cut off": lambda: http_error(503, CutOffAnswer()),
    "not reached": lambda: urllib.error.URLError("Name or service not known"),
    "timed out": lambda: TimeoutError("The read operation timed out"),
    "reset": lambda: ConnectionResetError("Connection reset by peer"),
    "closed": lambda: http.client.RemoteDisconnected("Remote end closed connection without response"),
    "cut off": CutOffAnswer,
}


def met(problem: Callable[[], Exception | Answer]) -> Answer:
    """What urlopen does when a request meets a problem: raises it, or returns an answer that can't be read whole."""
    found = problem()
    if isinstance(found, Exception):
        raise found
    return found


@pytest.fixture
def kit_catalog(store):
    """The kit platform and models, added to the test database's catalog for this test."""
    store.add_platform(Platform(KIT_PLATFORM, default_voice=KIT_VOICE))
    store.add_platform(Platform(QUIET_PLATFORM))
    for model in [*KIT_MODELS, QUIET_SPEECH]:
        store.add_model(model)
    return KIT_MODELS


def kit_project(pipeline, title, premise="A traveller returns home.", **options) -> str:
    """Create a project whose every step uses the kit platform (needs the kit_catalog fixture); returns its ID.

    It has no seeds unless given some, so each run picks a new one: tests about seeds set them.
    """
    project = pipeline.create_project(title, premise, **{"seeds": {}, **options})
    for step in (step for step in STEPS_BY_NAME.values() if step.MODEL_TYPE):
        model = next(model for model in KIT_MODELS if model.type is step.MODEL_TYPE)
        pipeline.set_model(project.id, step.NAME, model.platform, model.id)
    return project.id


@pytest.fixture
def project_id(pipeline, kit, kit_catalog):
    """A project whose every step uses the kit platform."""
    return kit_project(pipeline, "Test Movie", style="Muted film look")


@pytest.fixture
def live_sessions(db_engine):
    """Sessions that commit, so a worker's threads each have their own connection. What a test made is deleted
    when it ends: its projects (with their jobs, scenes and takes) and the IDs of those deleted, the kit catalog, the
    kit models' uses and the record of their calls, which outlives the projects."""
    sessions = make_session_factory(db_engine)
    kit_platforms = [KIT_PLATFORM, QUIET_PLATFORM]

    def clean():
        with sessions.begin() as session:
            session.execute(delete(ProjectRow).where(ProjectRow.id.in_(["test-movie", "other-movie"])))
            session.execute(delete(DeletedProjectRow))
            session.execute(delete(ModelRow).where(ModelRow.platform.in_(kit_platforms)))
            session.execute(delete(PlatformRow).where(PlatformRow.name.in_(kit_platforms)))
            session.execute(delete(LimitUseRow).where(LimitUseRow.limit_key.startswith("kit/")))
            session.execute(delete(ChargeRow).where(ChargeRow.model.startswith("kit/")))

    clean()
    yield sessions
    clean()


@pytest.fixture
def live_pipeline(live_sessions, tmp_path, kit):
    store = ProjectStore(live_sessions, MediaStore(tmp_path / "media"))
    store.add_platform(Platform(KIT_PLATFORM, default_voice=KIT_VOICE))
    store.add_platform(Platform(QUIET_PLATFORM))
    for model in [*KIT_MODELS, QUIET_SPEECH]:
        store.add_model(model)
    return Pipeline(store)


@pytest.fixture
def live_queue(live_sessions):
    return JobQueue(live_sessions)


@pytest.fixture
def live_project(live_pipeline):
    return kit_project(live_pipeline, "Test Movie", style="Muted film look")


# How long a thread waits for another to do its part before the test fails.
WAIT_SECONDS = 10


class AtOnce:
    """Two changes of one project at the same moment: the second starts when the first is about to be committed, and
    the first is committed once the second waits for it, or is done."""

    def __init__(self, sessions) -> None:
        self.sessions = sessions
        self._first: threading.Thread | None = None
        self._ready, self._go = threading.Event(), threading.Event()

    def _hold(self, session) -> None:
        if threading.current_thread() is self._first:
            self._first = None
            session.flush()
            self._ready.set()
            assert self._go.wait(WAIT_SECONDS), "The second change never came"

    def _begin(self, change: Callable[[], object]) -> None:
        self._first = threading.current_thread()
        change()

    def _waits(self) -> bool:
        """Whether a session of this database waits for another's lock."""
        waiting = "FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
        with self.sessions() as session:
            return bool(session.scalar(text(f"SELECT count(*) {waiting}")))

    def run(self, first: Callable[[], object], second: Callable[[], object]) -> None:
        with ThreadPoolExecutor(2) as pool:
            begun = pool.submit(self._begin, first)
            try:
                assert self._ready.wait(WAIT_SECONDS), "The first change was never made"
                other = pool.submit(second)
                deadline = time.monotonic() + WAIT_SECONDS
                while not other.done() and not self._waits():
                    assert time.monotonic() < deadline, "The second change neither waits nor is done"
                    time.sleep(0.01)
            finally:
                self._go.set()
            begun.result(WAIT_SECONDS)
            other.result(WAIT_SECONDS)


@pytest.fixture
def at_once(live_sessions) -> Iterator[AtOnce]:
    changes = AtOnce(live_sessions)
    event.listen(live_sessions, "before_commit", changes._hold)
    yield changes
    event.remove(live_sessions, "before_commit", changes._hold)


def mark_speakers(pipeline, project_id, scene):
    """Mark the middle of the keyframe as the speaker's face in each shot whose lip sync runs and has a keyframe, or
    for a shot without one, the middle of its video's first frame once it's made, as a user who marks every speaker
    rather than have lip sync find them does."""
    statuses = pipeline.status(project_id, scene)
    with_keyframes = {status.target.shot for status in statuses if status.step == "keyframe"}
    for status in statuses:
        if status.step == "lipsync" and status.state != "skipped":
            shot = status.target.shot
            picture = "keyframe" if shot in with_keyframes else "video"
            take = pipeline.slot(project_id, scene, picture, shot=shot).selected
            if take is not None:
                speaker = {"x": 0.5, "y": 0.5, picture: take}
                pipeline.set_settings(project_id, scene, "lipsync", {"speaker": speaker}, shot=shot)


def images_to_make(pipeline, project_id, scene, step="reference_image"):
    """The bible's outputs of a step (reference images, or sets) the scene's outputs wait for that can be made, as
    "Make the reference images" and "Make the sets" find them: every one but a must-match prop's image, which is
    uploaded."""
    statuses = pipeline.status(project_id, scene)
    uploaded = {status.target for status in statuses if status.target.is_asset and status.needs is not None}
    waited = dict.fromkeys(each.target for status in statuses for each in status.waits_for
                           if each.target.is_asset and each.step == step)
    return [target for target in waited if target not in uploaded]


def make_references(pipeline, project_id, scene):
    """Make each reference image the scene's outputs wait for (images_to_make), then each set, which is made from the
    location's images, as a user does with "Make the reference images" and "Make the sets" before running the scene
    again; a scene run makes neither."""
    for step in ("reference_image", "set"):
        for target in images_to_make(pipeline, project_id, scene, step):
            pipeline.generate_asset(project_id, target.asset_kind, target.asset_id, image=target.image, step=step)


def produce(pipeline, project_id, scene, *, marked=False):
    """Make the whole scene, or what's left of it, as a user does: every output a run makes, and whatever the user is
    asked for between runs: the reference images its shots wait for (make_references), once the script says which.
    Tests produce scenes only through this, so a new rule about what a run needs from the user is followed here, in
    one place. marked: mark every speaker (mark_speakers) once the pictures they're marked on are made and before lip
    sync runs, so each output is made once, from the marks."""
    if not marked:
        pipeline.run_all(project_id, scene)
        make_references(pipeline, project_id, scene)
        pipeline.run_all(project_id, scene)
        return
    # The scene's steps: those of the project's own outputs (the whole film) aren't made in a scene.
    names = [step.NAME for step in pipeline._context(project_id, scene).workflow.steps if step.SCOPE != "project"]
    for name in names[: names.index("lipsync")] if "lipsync" in names else names:
        if name == "reference_image":
            make_references(pipeline, project_id, scene)
        elif name != "set":
            pipeline.run(project_id, scene, name)
    mark_speakers(pipeline, project_id, scene)
    pipeline.run_all(project_id, scene)


def states(pipeline, project_id, scene, step_name=None):
    """Slot states of a scene, keyed by (step, effect, shot, asset or place ID, or None for the whole scene)."""
    return {
        (status.step, status.target.effect or status.target.shot or status.target.asset_id): status.state
        for status in pipeline.status(project_id, scene)
        if step_name is None or status.step == step_name
    }
