"""A public demo: guests, what they reach and may use, the mock models alone, and sweeping expired guests."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import not_storable
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_routes import NOT_IDS, PROJECT_ROUTES, under

from server.api.app import create_app
from server.api.deps import require_own_project
from server.api.routes import projects as projects_routes
from server.clients.base_client import BaseClient, PlatformNotRunError
from server.clients.local_client import ollama_text
from server.constants.ai_platforms import ModelType
from server.db.tables import ChargeRow, SceneRow, SessionRow, UserRow
from server.deployment.demo import (
    DEMO_PLATFORMS,
    MAX_GUEST_HOURS,
    NOT_IN_DEMO,
    Demo,
    DemoConfigError,
    GuestThrottle,
    TooManyGuestsError,
    load_demo,
    sweep_guests,
)
from server.paths import DEMO_FILE
from server.production.store import ProjectNotFoundError

DEMO = Demo(source_url="https://example.com/mythra", guest_hours=24, max_guests=10, guests_per_address_per_hour=10,
            max_projects=3, max_scenes=5, max_project_mb=200)
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def demo_app(pipeline, queue, users, **changes) -> TestClient:
    return TestClient(create_app(pipeline, queue, users, demo=DEMO.model_copy(update=changes)))


def start_guest(client: TestClient, address: str | None = "203.0.113.7") -> dict:
    response = client.post("/auth/guest", json={"address": address})
    assert response.status_code == 201, response.json()
    return response.json()


def as_guest(client: TestClient, address: str | None = "203.0.113.7") -> dict:
    """Headers of a new guest's session."""
    return {"Authorization": f"Bearer {start_guest(client, address)['token']}"}


def create(client: TestClient, headers: dict, title: str = "My Film") -> str:
    response = client.post("/projects", json={"title": title, "premise": "A test."}, headers=headers)
    assert response.status_code == 201, response.json()
    return response.json()["id"]


@pytest.fixture
def suffix(monkeypatch):
    """Guests' project IDs end with "-abc123"."""
    monkeypatch.setattr(projects_routes, "guest_id_suffix", lambda: "abc123")


# The demo's values


def demo_file(tmp_path, guest_hours: int | str):
    """A demo file, valid but perhaps for its guest_hours, which is written as given."""
    path = tmp_path / "demo.toml"
    path.write_text(
        f'source_url = "https://example.com/mythra"\nguest_hours = {guest_hours}\nmax_guests = 10\n'
        "guests_per_address_per_hour = 10\nmax_projects = 3\nmax_scenes = 5\nmax_project_mb = 200\n"
    )
    return path


def test_the_tracked_demo_file_is_valid():
    assert load_demo(DEMO_FILE).max_projects >= 1


def test_an_invalid_demo_file_says_where(tmp_path):
    path = tmp_path / "demo.toml"
    path.write_text('source_url = "https://example.com"\nguest_hours = 0\n')
    with pytest.raises(DemoConfigError, match=r"demo\.toml: guest_hours"):
        load_demo(path)


def test_a_demo_files_guests_last_a_year_at_most(tmp_path):
    assert MAX_GUEST_HOURS == 8760
    demo = load_demo(demo_file(tmp_path, MAX_GUEST_HOURS))
    assert demo.guest_lifetime == timedelta(days=365)
    assert NOW + demo.guest_lifetime == datetime(2027, 12, 15, 12, tzinfo=UTC)
    # An hour more is refused, saying which value and the most it can be, and nothing else of the file.
    with pytest.raises(DemoConfigError, match=r"^demo\.toml: guest_hours: [^;]*8760$"):
        load_demo(demo_file(tmp_path, MAX_GUEST_HOURS + 1))
    # The hours are a whole number, as they were: a year's written otherwise isn't read as one.
    for written in ("8760.0", '"8760"', "true"):
        with pytest.raises(DemoConfigError, match=r"^demo\.toml: guest_hours: [^;]*$"):
            load_demo(demo_file(tmp_path, written))


def test_guest_hours_too_many_to_count_are_refused_when_the_file_is_read(tmp_path):
    for hours in (70_000_000, 24_000_000_000, 10**30):
        # No end can be made of these: the date, or the hours themselves, are past what Python holds.
        with pytest.raises(OverflowError):
            _ = NOW + timedelta(hours=hours)
        with pytest.raises(DemoConfigError, match=r"^demo\.toml: guest_hours: "):
            load_demo(demo_file(tmp_path, hours))


def test_the_deployment_says_whether_its_a_demo_without_a_login(pipeline, queue, users):
    with TestClient(create_app(pipeline, queue, users)) as client:
        assert client.get("/deployment").json() == {"demo": None}
    with demo_app(pipeline, queue, users, max_projects=2) as client:
        assert client.get("/deployment").json() == {
            "demo": {"source_url": "https://example.com/mythra", "guest_hours": 24, "max_projects": 2, "max_scenes": 5,
                     "max_project_mb": 200}
        }


# Guests


def test_a_guest_is_logged_in_until_they_expire(pipeline, queue, users):
    with demo_app(pipeline, queue, users) as client:
        login = start_guest(client)
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {login['token']}"}).json()
    assert me["username"].startswith("guest-")
    assert me["must_change_password"] is False
    expires = datetime.fromisoformat(me["expires_at"])
    assert timedelta(hours=23) < expires - datetime.now(UTC) <= timedelta(hours=24)


def test_a_guest_of_a_year_starts(pipeline, queue, users, db_sessions):
    with demo_app(pipeline, queue, users, guest_hours=MAX_GUEST_HOURS) as client:
        before = datetime.now(UTC)
        login = start_guest(client)
        after = datetime.now(UTC)
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {login['token']}"})
    assert me.status_code == 200
    # The end the answer gives is what the client keeps the login until, and what the guest and their session have.
    expires = datetime.fromisoformat(login["user"]["expires_at"])
    assert before + timedelta(days=365) <= expires <= after + timedelta(days=365)
    assert datetime.fromisoformat(me.json()["expires_at"]) == expires
    with db_sessions() as session:
        guest = login["user"]["id"]
        assert session.get(UserRow, guest).expires_at == expires
        assert session.scalar(select(SessionRow.expires_at).where(SessionRow.user_id == guest)) == expires


def test_only_a_demo_starts_guests(client):
    assert client.post("/auth/guest", json={}).status_code == 404


def test_a_full_demo_starts_no_more_guests(pipeline, queue, users):
    with demo_app(pipeline, queue, users, max_guests=1) as client:
        start_guest(client)
        response = client.post("/auth/guest", json={"address": "198.51.100.1"})
    assert response.status_code == 503
    assert response.json()["detail"] == "The demo is full right now. Try again later."


def test_an_address_starts_a_few_guests_an_hour(pipeline, queue, users):
    with demo_app(pipeline, queue, users, guests_per_address_per_hour=1) as client:
        start_guest(client, "203.0.113.7")
        refused = client.post("/auth/guest", json={"address": "203.0.113.7"})
        start_guest(client, "198.51.100.1")
    assert refused.status_code == 429


def test_the_throttle_forgets_after_an_hour():
    clock = [1000.0]
    throttle = GuestThrottle(2, clock=lambda: clock[0])
    throttle.take("a")
    throttle.take("a")
    with pytest.raises(TooManyGuestsError):
        throttle.take("a")
    clock[0] += 3600
    throttle.take("a")


# What a guest reaches


def test_a_guest_reaches_only_their_own_projects(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        first, second = as_guest(client), as_guest(client)
        project = create(client, first)
        scene = client.post(f"/projects/{project}/scenes", json={}, headers=first).json()["number"]
        job = client.post(f"/projects/{project}/scenes/{scene}/jobs", json={"step": "script"}, headers=first).json()

        assert [each["id"] for each in client.get("/projects", headers=first).json()] == [project]
        assert client.get("/projects", headers=second).json() == []
        for path in (f"/projects/{project}", f"/projects/{project}/scenes", f"/projects/{project}/jobs",
                     f"/projects/{project}/scenes/{scene}/slots/script/file", f"/jobs/{job['id']}"):
            response = client.get(path, headers=second)
            assert response.status_code == 404, path
        assert client.post(f"/jobs/{job['id']}/cancel", headers=second).status_code == 404
        assert client.delete(f"/projects/{project}", headers=second).status_code == 404
        suggest = {"field": "premise", "draft": {}, "project_id": project}
        suggestion = client.post("/suggestions", json=suggest, headers=second)
        assert suggestion.status_code == 404
        assert client.get(f"/projects/{project}", headers=first).status_code == 200

        # Whoever runs the demo sees every project.
        token = users.login("admin", "admin-password").token
        listed = client.get("/projects", headers={"Authorization": f"Bearer {token}"}).json()
    assert [each["id"] for each in listed] == [project]


def test_anothers_job_answers_as_a_job_that_isnt_there(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        first, second = as_guest(client), as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}

        def queued(headers: dict) -> dict:
            """A script job in a new project of theirs. No worker runs, so it stays queued."""
            project = create(client, headers)
            scene = client.post(f"/projects/{project}/scenes", json={}, headers=headers).json()["number"]
            return client.post(f"/projects/{project}/scenes/{scene}/jobs", json={"step": "script"},
                               headers=headers).json()

        def answer(method: str, path: str, headers: dict) -> tuple[int, bytes]:
            response = client.request(method, path, headers=headers)
            return response.status_code, response.content

        guests, admins = queued(first), queued(admin)
        assert (guests["project_id"], admins["project_id"]) == ("my-film-abc123", "my-film")
        missing = max(guests["id"], admins["id"]) + 1000

        for method, path in (("GET", "/jobs/{}"), ("POST", "/jobs/{}/cancel")):
            gone = client.request(method, path.format(missing), headers=second)
            assert (gone.status_code, gone.json()) == (404, {"detail": f"No job {missing}"})
            for job in (guests, admins):
                same = (404, gone.content.replace(str(missing).encode(), str(job["id"]).encode()))
                # However its number is written: the route reads "12.0", "+12" and " 12" as job 12 too.
                for written in ("{}", "{}.0", "+{}", " {}"):
                    asked = path.format(written.format(job["id"]))
                    assert answer(method, asked, second) == same, (method, asked)
            # So does an ID that isn't a job's number, named as it was written, though the route refuses those for
            # other users. The third is "12" in full-width digits, which int() takes and the route doesn't.
            for job_id in ("abc", "1.5", "\uff11\uff12", "-1"):
                refused = client.request(method, path.format(job_id), headers=second)
                assert (refused.status_code, refused.json()) == (404, {"detail": f"No job {job_id}"}), (method, job_id)
            assert answer(method, path.format("abc"), admin)[0] == 422
            # No route has the path without an ID.
            assert answer(method, path.format(""), second) == (404, b'{"detail":"Not Found"}')

        # Nothing of anyone else's was cancelled, and each still reaches what they could.
        assert client.get(f"/jobs/{guests['id']}", headers=first).json()["status"] == "queued"
        assert client.get(f"/jobs/{admins['id']}", headers=admin).json()["status"] == "queued"
        assert client.get(f"/jobs/{guests['id']}", headers=admin).status_code == 200
        # A guest's own job is theirs however its number is written: the route reads each of these as the check does,
        # and so does an account's.
        for written in ("{}", "{}.0", "+{}", " {}"):
            for job, headers in ((guests, first), (admins, admin)):
                asked = f"/jobs/{written.format(job['id'])}"
                assert client.get(asked, headers=headers).json()["id"] == job["id"], asked
        cancelled = client.post(f"/jobs/{guests['id']}/cancel", headers=first)
    assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")


def test_a_number_no_job_can_have_answers_a_guest_as_a_job_that_isnt_there(pipeline, queue, users):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        guest = as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        for method, path in (("GET", "/jobs/{}"), ("POST", "/jobs/{}/cancel")):
            # The largest number the database can give a job, which no job has.
            gone = client.request(method, path.format(2**31 - 1), headers=guest)
            assert (gone.status_code, gone.json()) == (404, {"detail": "No job 2147483647"}), method
            # A number past it, or below 1, is named as it was written and answered byte for byte the same, though the
            # route refuses it for other users.
            for written in ("2147483648", "2147483648.0", "9" * 30, "0", "-2147483649"):
                asked = client.request(method, path.format(written), headers=guest)
                same = (404, gone.content.replace(b"2147483647", written.encode()))
                assert (asked.status_code, asked.content) == same, (method, written)
                assert client.request(method, path.format(written), headers=admin).status_code == 422, (method, written)


def test_a_number_no_scene_can_have_is_refused_in_a_guests_own_project_as_for_anyone(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    routes = (
        ("GET", "/projects/{}/scenes/{}", None),
        ("DELETE", "/projects/{}/scenes/{}", None),
        ("POST", "/projects/{}/scenes/{}/jobs", {"action": "run_all"}),
        ("GET", "/projects/{}/locations/town/set/view?scene={}", None),
    )
    with demo_app(pipeline, queue, users) as client:
        first, second = as_guest(client), as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        project = create(client, first)

        def answer(route: tuple, headers: dict, scene: object, project_id: str = project) -> tuple[int, bytes]:
            method, path, body = route
            response = client.request(method, path.format(project_id, scene), headers=headers, json=body)
            return response.status_code, response.content

        for route in routes:
            # In their own project, the largest number a scene can have is a scene that isn't there, and one no scene
            # can have is refused, as for other users.
            gone = answer(route, first, 2**31 - 1)
            assert gone == (404, b'{"detail":"Project \'my-film-abc123\' has no such scene"}'), route
            for written in ("2147483648", "9" * 30, "0", "-1"):
                assert answer(route, first, written)[0] == 422, (route, written)
                assert answer(route, admin, written)[0] == 422, (route, written)
            # In anyone else's, the project isn't there, whatever the scene: byte for byte what a project nobody has
            # answers.
            for written in ("1", "2147483647", "2147483648", "0", "abc"):
                nobodys = answer(route, second, written, "no-such-film")
                assert nobodys[0] == 404, (route, written)
                same = (404, nobodys[1].replace(b"no-such-film", project.encode()))
                assert answer(route, second, written) == same, (route, written)
        assert client.get(f"/projects/{project}/jobs", headers=first).json() == []


def test_text_no_projects_id_can_be_answers_a_guest_as_it_answers_anyone(pipeline, queue, users, suffix, monkeypatch):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        first, second = as_guest(client), as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        project = create(client, first)
        assert project == "my-film-abc123"
        asked = []

        def asking(project_id):
            asked.append(project_id)
            return whose(project_id)

        # What tells whether a project is a guest's own: it isn't asked for text that's no project's ID.
        whose = pipeline.store.project_owner
        monkeypatch.setattr(pipeline.store, "project_owner", asking)

        def answer(method: str, path: str, written: str, headers: dict) -> tuple[int, dict]:
            response = client.request(method, under(path, written), headers=headers)
            return response.status_code, response.json()

        # On every route, a guest is answered as anyone is.
        for written in NOT_IDS:
            for method, path in PROJECT_ROUTES:
                assert answer(method, path, written, first) == (404, {"detail": f"No project {written!r}"}), (
                    method, path, written)
        # So are another guest and whoever runs the demo, and so is each of them for the ID of the guest's own
        # project with a NUL after it or in capitals, which is no more theirs than anyone else's.
        some = [("GET", "/projects/{project_id}"), ("GET", "/projects/{project_id}/jobs"),
                ("POST", "/projects/{project_id}/scenes"), ("DELETE", "/projects/{project_id}")]
        assert set(some) <= set(PROJECT_ROUTES)
        for written in (*NOT_IDS, project + "\x00", "My-Film-abc123"):
            for method, path in some:
                for headers in (first, second, admin):
                    assert answer(method, path, written, headers) == (404, {"detail": f"No project {written!r}"}), (
                        method, path, written)
        assert asked == []

        # A project's ID is still asked for, and the project is only its guest's.
        assert client.get(f"/projects/{project}", headers=second).json() == {"detail": f"No project {project!r}"}
        assert client.get(f"/projects/{project}", headers=first).status_code == 200
        assert asked == [project, project]
        # So is the longest a guest's can be.
        longest = create(client, first, "A" * 80)
        assert longest == "a" * 57 + "-abc123"
        assert client.get(f"/projects/{longest}", headers=first).json()["id"] == longest
        # A suggestion names its project in the body, where text that isn't an ID is refused as for anyone.
        suggest = {"field": "premise", "draft": {}, "project_id": "\x00"}
        refused = client.post("/suggestions", json=suggest, headers=first)
        assert refused.status_code == 422
        # And for that, not for something else in what was sent.
        assert [each["loc"] for each in refused.json()["detail"]] == [["body", "project_id"]]


def test_a_demo_refuses_text_the_database_cant_hold_from_anyone(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users) as client:
        # A visitor's, who has no login: at the login, and as the address a guest starts from, which starts none.
        login = client.post("/auth/login", json={"username": "guest\x00", "password": "p"})
        assert (login.status_code, login.json()["detail"]) == (422, not_storable("body", "username"))
        started = client.post("/auth/guest", json={"address": "203.0.113.7\x00"})
        assert (started.status_code, started.json()["detail"]) == (422, not_storable("body", "address"))
        assert users.count_guests(datetime.now(UTC)) == 0

        first, second = as_guest(client), as_guest(client, "198.51.100.1")
        project = create(client, first)
        # A guest's, in what they may reach.
        title = {"title": "\x00", "premise": "A test."}
        refused = client.post("/projects", json=title, headers=first)
        assert (refused.status_code, refused.json()["detail"]) == (422, not_storable("body", "title"))
        renamed = client.patch(f"/projects/{project}", json={"title": "\x00"}, headers=first)
        assert (renamed.status_code, renamed.json()["detail"]) == (422, not_storable("body", "title"))
        # Another guest is told of that project what they're told whatever they send: that it isn't there.
        others = client.patch(f"/projects/{project}", json={"title": "\x00"}, headers=second)
        assert (others.status_code, others.json()) == (404, {"detail": f"No project {project!r}"})
        # A job's number that isn't one stays the job that isn't there, which is all a guest is told of any job but
        # their own (require_own_project).
        job = client.get("/jobs/%00", headers=first)
        assert (job.status_code, job.json()) == (404, {"detail": "No job \x00"})
        assert [each["id"] for each in client.get("/projects", headers=first).json()] == [project]
        assert client.get(f"/projects/{project}", headers=first).json()["title"] == "My Film"


def test_a_guests_start_that_isnt_sent_as_json_is_refused_and_starts_none(pipeline, queue, users):
    with demo_app(pipeline, queue, users) as client:
        # Bytes that aren't text, which the route gets as they came and no answer could repeat.
        for headers in ({"Content-Type": "text/plain"}, {}):
            refused = client.post("/auth/guest", content=b"\xff", headers=headers)
            assert refused.status_code == 422, (headers, refused.content)
            assert [(each["type"], each["loc"], sorted(each)) for each in refused.json()["detail"]] == [
                ("model_attributes_type", ["body"], ["loc", "msg", "type"])]
        assert users.count_guests(datetime.now(UTC)) == 0
        start_guest(client)
        assert users.count_guests(datetime.now(UTC)) == 1


def test_a_guests_check_reads_the_project_as_the_check_before_it_does(pipeline, queue, users, monkeypatch):
    # On its own, as if it stood first among the checks: it asks whose a project is only for an ID.
    guest = users.create_guest(datetime.now(UTC) + timedelta(hours=1)).user
    monkeypatch.setattr(pipeline.store, "project_owner", lambda project_id: pytest.fail(f"Asked for {project_id!r}"))
    for written in NOT_IDS:
        request = Request({"type": "http", "path_params": {"project_id": written}})
        with pytest.raises(ProjectNotFoundError) as refused:
            require_own_project(request, guest, pipeline, queue)
        assert str(refused.value) == f"No project {written!r}"


def test_a_guests_project_id_ends_with_a_suffix(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        assert create(client, as_guest(client)) == "my-film-abc123"
        token = users.login("admin", "admin-password").token
        assert create(client, {"Authorization": f"Bearer {token}"}) == "my-film"
    assert pipeline.store.project_owner("my-film-abc123") != pipeline.store.project_owner("my-film")


def test_nothing_tells_a_guest_of_anothers_project(pipeline, queue, users, monkeypatch):
    # The second guest's first suffix is the one the first guest's project has.
    suffixes = iter(["abc123", "abc123", "def456"])
    monkeypatch.setattr(projects_routes, "guest_id_suffix", lambda: next(suffixes))
    with demo_app(pipeline, queue, users) as client:
        assert create(client, as_guest(client)) == "my-film-abc123"
        assert create(client, as_guest(client)) == "my-film-def456"
    assert pipeline.store.project_owner("my-film-abc123") != pipeline.store.project_owner("my-film-def456")


def choose(client: TestClient, headers: dict, project_id: str, **more) -> tuple[int, bytes]:
    """The answer to creating a project with an ID of the user's own choosing."""
    body = {"title": "Another", "premise": "A test.", "id": project_id, **more}
    response = client.post("/projects", json=body, headers=headers)
    return response.status_code, response.content


def test_a_guest_cant_choose_a_project_id(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        first, second = as_guest(client), as_guest(client)
        assert create(client, admin) == "my-film"
        assert create(client, first) == "my-film-abc123"
        assert create(client, second, "Own") == "own-abc123"

        # One that an account's project has, another guest's, their own, and one that's free: the same answer, whole.
        refused = (400, b'{"detail":"A project\'s ID is made from its title in this demo. Leave out the \\"id\\"."}')
        for project_id in ("my-film", "my-film-abc123", "own-abc123", "free"):
            assert choose(client, second, project_id) == refused, project_id
        # Refused before anything else of the project is looked at: a workflow that isn't there is said only of an ID
        # that isn't taken.
        assert choose(client, second, "my-film", workflow="no-such") == refused
        assert choose(client, second, "free", workflow="no-such") == refused
        assert b"No workflow 'no-such'" in choose(client, admin, "free", workflow="no-such")[1]
        # Null is leaving it out.
        made = client.post("/projects", json={"title": "Another", "premise": "A test.", "id": None}, headers=second)
        assert (made.status_code, made.json()["id"]) == (201, "another-abc123")
        mine = [each["id"] for each in client.get("/projects", headers=second).json()]
    assert sorted(mine) == ["another-abc123", "own-abc123"]
    assert pipeline.store.project_ids() == ["another-abc123", "my-film", "my-film-abc123", "own-abc123"]


def test_a_guest_who_has_all_their_projects_is_told_so_whatever_id_they_send(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users, max_projects=1) as client:
        first, second = as_guest(client), as_guest(client)
        assert create(client, first) == "my-film-abc123"
        assert create(client, second, "Own") == "own-abc123"
        full = client.post("/projects", json={"title": "Another", "premise": "A test."}, headers=second)
        assert full.json() == {"detail": "A guest can keep 1 projects at once in this demo. Delete one first."}
        for project_id in ("my-film-abc123", "own-abc123", "free"):
            assert choose(client, second, project_id) == (400, full.content), project_id


def test_an_account_still_chooses_a_project_id_in_a_demo(pipeline, queue, users, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        assert create(client, as_guest(client)) == "my-film-abc123"
        taken = (400, b'{"detail":"Project \'my-film-abc123\' already exists"}')
        assert choose(client, admin, "my-film-abc123") == taken
        assert choose(client, admin, "chosen")[0] == 201
    assert pipeline.store.project_ids() == ["chosen", "my-film-abc123"]


def test_a_guest_cant_choose_a_project_id_where_theres_no_demo_either(pipeline, queue, users, suffix):
    # A guest left over where a demo was: what a guest may send goes by who asks, not by whether a demo runs.
    users.create_user("admin", "admin-password")
    guest = {"Authorization": f"Bearer {users.create_guest(datetime.now(UTC) + timedelta(hours=1)).token}"}
    with TestClient(create_app(pipeline, queue, users)) as client:
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        assert create(client, admin) == "my-film"
        refused = (400, b'{"detail":"A project\'s ID is made from its title in this demo. Leave out the \\"id\\"."}')
        for project_id in ("my-film", "free"):
            assert choose(client, guest, project_id) == refused, project_id
        assert create(client, guest, "Own") == "own-abc123"
    assert pipeline.store.project_ids() == ["my-film", "own-abc123"]


def test_a_guests_chosen_project_id_is_refused_before_its_looked_up(pipeline, queue, users, suffix, monkeypatch):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        assert create(client, {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}) == "my-film"
        guest = as_guest(client)
        asked = []
        # Whatever would tell whether an ID or a title is taken: the answer mustn't wait on any of them.
        def noting(name, ask):
            def asking(*args):
                asked.append(name)
                return ask(*args)

            return asking

        for name in ("project_exists", "project_title", "project_owner"):
            monkeypatch.setattr(pipeline.store, name, noting(name, getattr(pipeline.store, name)))
        assert choose(client, guest, "my-film")[0] == 400
        assert choose(client, guest, "free")[0] == 400
    assert asked == []


def test_a_guests_title_can_be_in_any_script(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users) as client:
        assert create(client, as_guest(client), "לילה") == "project-2642b4-abc123"


def test_a_long_title_leaves_room_for_the_suffix(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users) as client:
        project = create(client, as_guest(client), "A" * 80)
    assert project == "a" * 57 + "-abc123"


# What a guest may use


def test_a_guest_keeps_a_few_projects(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users, max_projects=1) as client:
        guest = as_guest(client)
        create(client, guest)
        response = client.post("/projects", json={"title": "Another", "premise": "A test."}, headers=guest)
    assert response.status_code == 400
    assert response.json()["detail"] == "A guest can keep 1 projects at once in this demo. Delete one first."


def test_a_guests_project_has_a_few_scenes(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users, max_scenes=1) as client:
        guest = as_guest(client)
        project = create(client, guest)
        assert client.post(f"/projects/{project}/scenes", json={}, headers=guest).status_code == 201
        response = client.post(f"/projects/{project}/scenes", json={}, headers=guest)
    assert response.status_code == 400
    assert "1 scenes" in response.json()["detail"]


def test_a_scene_is_restored_only_where_theres_room(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users, max_scenes=1) as client:
        guest = as_guest(client)
        scenes = f"/projects/{(project := create(client, guest))}/scenes"
        assert client.post(scenes, json={}, headers=guest).status_code == 201
        assert client.delete(f"{scenes}/1", headers=guest).status_code == 204
        # A scene in the trash takes no room.
        assert client.post(scenes, json={}, headers=guest).json() == {"number": 2}
        restore = f"/projects/{project}/trash/scenes/1/restore"
        refused = client.post(restore, headers=guest)
        assert (refused.status_code, refused.json()["detail"]) == (
            400, "A project can have 1 scenes in this demo. Delete one first.")
        client.delete(f"{scenes}/2", headers=guest)
        assert client.post(restore, headers=guest).status_code == 204


def test_uploads_stop_once_a_project_is_full(pipeline, queue, users, suffix):
    with demo_app(pipeline, queue, users, max_project_mb=1) as client:
        guest = as_guest(client)
        project = create(client, guest)
        files = {"file": ("logo.png", b"not checked before the room", "image/png")}
        pipeline.store.media.write(f"{project}/big.bin", bytes(1024 * 1024))
        response = client.post(f"/projects/{project}/graphics", data={"name": "Logo"}, files=files, headers=guest)
    assert response.status_code == 400
    assert "1 MB" in response.json()["detail"]


# Deleting


@pytest.mark.parametrize("deleted_by", ["the guest", "an account"])
def test_a_guests_project_goes_at_once_and_its_id_isnt_kept(
    pipeline, queue, users, db_sessions, suffix, deleted_by
):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users, max_projects=1) as client:
        guest = as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        own, project = create(client, admin), create(client, guest)
        pipeline.store.media.write(f"{project}/file.bin", b"media")

        response = client.delete(f"/projects/{project}", headers=guest if deleted_by == "the guest" else admin)

        assert response.status_code == 204
        assert pipeline.store.project_ids() == [own]
        assert not pipeline.store.media.path(project).exists()
        assert pipeline.store.project_title(project) is None
        # So there's room for another at once.
        assert create(client, guest) == project
        # An account's goes to the trash, in a demo too.
        client.delete(f"/projects/{own}", headers=admin)
        assert [each["id"] for each in client.get("/trash/projects", headers=admin).json()] == [own]


def test_a_guest_reaches_nothing_in_the_trash_of_anyone_else(pipeline, queue, users, monkeypatch, suffix):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        guest, other = as_guest(client), as_guest(client)
        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        accounts, others = create(client, admin, "Theirs"), create(client, other, "Others")
        # Another guest's is in the trash only if its deletion was cut short.
        with monkeypatch.context() as cut_short:
            cut_short.setattr(pipeline, "delete_project_for_good", lambda project_id: None)
            for project in (accounts, others):
                assert client.delete(f"/projects/{project}", headers=admin).status_code == 204
        trashed = {each["id"] for each in client.get("/trash/projects", headers=admin).json()}
        assert trashed == {accounts, others}

        assert client.get("/trash/projects", headers=guest).json() == []
        assert [each["id"] for each in client.get("/trash/projects", headers=other).json()] == [others]
        # They're told of these what they're told of one that never was.
        for project in (accounts, others, "no-such-film"):
            for refused in (client.post(f"/trash/projects/{project}/restore", headers=guest),
                            client.delete(f"/trash/projects/{project}", headers=guest)):
                assert (refused.status_code, refused.json()) == (404, {"detail": f"No project {project!r}"})
        assert {each["id"] for each in client.get("/trash/projects", headers=admin).json()} == trashed


# What a demo leaves out


def test_a_demo_has_no_settings_or_media_routes(pipeline, queue, users):
    users.create_user("admin", "admin-password")
    with demo_app(pipeline, queue, users) as client:
        headers = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        for path in ("/settings/keys", "/settings/default-models", "/settings/prices", "/media/orphans"):
            assert client.get(path, headers=headers).status_code == 404, path


def test_a_demo_lists_other_platforms_models_as_not_in_it(pipeline, queue, users, missing_libraries, monkeypatch):
    # A demo built without the "local" extra says its own reason for the local models first, and never asks Ollama.
    missing_libraries.add("torch")
    monkeypatch.setattr(ollama_text, "pulled", lambda: pytest.fail("The demo asked Ollama which models it has"))
    with demo_app(pipeline, queue, users) as client:
        guest = as_guest(client)
        models = client.get("/models", headers=guest).json()
        others = [model for model in models if model["platform"] not in DEMO_PLATFORMS]
        assert others, "the catalog lists other platforms' models"
        assert {model["unavailable"] for model in others} == {NOT_IN_DEMO}
        assert all(model["unavailable"] is None for model in models if model["platform"] == "mock")
        assert any(model["platform"] == "local" for model in others)
        assert {model["unavailable_kind"] for model in others} == {"not_run"}

        other = next(model for model in others if model["type"] == "text")
        response = client.post("/projects", json={
            "title": "Real", "premise": "A test.", "models": {"text": {"platform": other["platform"],
                                                                        "model_id": other["id"]}},
        }, headers=guest)
    assert response.status_code == 400
    assert NOT_IN_DEMO in response.json()["detail"]


def test_a_demo_makes_no_client_of_another_platform(pipeline, queue, users):
    with demo_app(pipeline, queue, users):
        model = next(model for model in pipeline.available_models(ModelType.IMAGE) if model.platform == "local")
        with pytest.raises(PlatformNotRunError, match=NOT_IN_DEMO):
            BaseClient.get_client_class(model.platform, model.type)(model)
        mock = next(model for model in pipeline.available_models(ModelType.IMAGE) if model.platform == "mock")
        BaseClient.get_client_class(mock.platform, mock.type)(mock)
    # An app that isn't a demo runs every platform again.
    create_app(pipeline, queue, users)
    BaseClient.get_client_class(model.platform, model.type)(model)


# Sweeping expired guests


def charges(db_sessions, user_id: int) -> int:
    with db_sessions() as session:
        return session.scalar(select(func.count()).select_from(ChargeRow).where(ChargeRow.user_id == user_id)) or 0


def guest_with_project(pipeline, users, db_sessions, expires_at: datetime, title: str) -> tuple[int, str]:
    guest = users.create_guest(expires_at).user
    project = pipeline.create_project(title, "A test.", owner_id=guest.id).id
    pipeline.store.media.write(f"{project}/file.bin", b"media")
    with db_sessions.begin() as session:
        session.add(ChargeRow(user_id=guest.id, project_id=project, kind="suggestion", model="mock/mock-text",
                              usage={}, succeeded=True))
    return guest.id, project


def test_a_sweep_deletes_expired_guests_with_what_they_made(pipeline, users, queue, db_sessions):
    gone, old = guest_with_project(pipeline, users, db_sessions, NOW - timedelta(minutes=1), "Old")
    kept, new = guest_with_project(pipeline, users, db_sessions, NOW + timedelta(hours=1), "New")

    swept = sweep_guests(pipeline, users, queue, NOW)

    assert len(swept) == 1 and swept[0].startswith("guest-")
    assert not pipeline.store.project_exists(old)
    assert not pipeline.store.media.path(old).exists()
    assert charges(db_sessions, gone) == 0
    with db_sessions() as session:
        assert session.get(UserRow, gone) is None
        assert session.get(UserRow, kept) is not None
    assert pipeline.store.project_exists(new)
    assert charges(db_sessions, kept) == 1


def test_a_sweep_deletes_a_guests_trash_with_them(pipeline, users, queue, db_sessions):
    _, project = guest_with_project(pipeline, users, db_sessions, NOW - timedelta(minutes=1), "Old")
    pipeline.delete_scene(project, pipeline.new_scene(project))
    pipeline.store.media.write(f"{project}/scenes/001/voice/take_01.mp3", b"a line")

    assert len(sweep_guests(pipeline, users, queue, NOW)) == 1

    assert not pipeline.store.media.path(project).exists()
    with db_sessions() as session:
        assert session.scalar(select(func.count()).select_from(SceneRow).where(SceneRow.project_id == project)) == 0


def test_a_sweep_deletes_a_guests_project_that_was_left_in_the_trash(pipeline, users, queue, monkeypatch, db_sessions):
    _, project = guest_with_project(pipeline, users, db_sessions, NOW - timedelta(minutes=1), "Old")
    # Their deletion of it was cut short once it was moved.
    monkeypatch.setattr(pipeline, "delete_project_for_good", lambda project_id: None)
    pipeline.delete_project(project)
    monkeypatch.undo()
    assert [each.id for each in pipeline.trashed_projects()] == [project]

    assert len(sweep_guests(pipeline, users, queue, NOW)) == 1

    assert (pipeline.trashed_projects(), pipeline.store.project_ids()) == ([], [])
    assert not pipeline.store.media.path(project).exists()


def test_a_sweep_waits_for_a_guests_running_job(pipeline, users, queue, db_sessions):
    guest, project = guest_with_project(pipeline, users, db_sessions, NOW - timedelta(minutes=1), "Busy")
    scene = pipeline.new_scene(project)
    running = queue.enqueue_run(project, scene, "run", step="script", user_id=guest)
    queue.claim("test-worker")
    queued = queue.enqueue_run(project, scene, "run", step="voice", user_id=guest)

    assert sweep_guests(pipeline, users, queue, NOW) == []

    assert pipeline.store.project_exists(project)
    assert queue.get(queued.id).status == "cancelled"
    assert queue.get(running.id).status == "running"
    with db_sessions() as session:
        assert session.get(UserRow, guest) is not None
