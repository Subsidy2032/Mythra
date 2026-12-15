import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, update

from server.api.app import create_app
from server.auth import users as users_module
from server.auth.users import ADMIN_USERNAME, AuthenticationError, hash_password, verify_password
from server.db.tables import SessionRow

PASSWORD = "correct horse battery"
NEW_PASSWORD = "staple and a new horse"


@pytest.fixture
def client(pipeline, queue, users):
    with TestClient(create_app(pipeline, queue, users)) as client:
        yield client


@pytest.fixture
def alice(users):
    return users.create_user("alice", PASSWORD)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def log_in(client, username="alice", password=PASSWORD):
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.json()
    return response.json()["token"]


def test_passwords_are_salted_hashes():
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first) and verify_password(PASSWORD, second)
    assert not verify_password("wrong password", first)


def test_ensure_admin_creates_the_first_user_once_and_logs_its_password(users, monkeypatch, caplog):
    monkeypatch.setattr(users_module, "generate_password", lambda: "generated-password")
    caplog.set_level("WARNING", logger="server")

    assert users.ensure_admin() == "generated-password"
    [record] = caplog.records
    assert record.levelname == "WARNING"
    assert record.fields == {"username": ADMIN_USERNAME, "password": "generated-password"}

    monkeypatch.setattr(users_module, "generate_password", lambda: "another-password")
    assert users.ensure_admin() is None
    assert len(caplog.records) == 1
    # The first password still works, and has to be changed.
    login = users.login(ADMIN_USERNAME, "generated-password")
    assert (login.user.username, login.user.must_change_password) == (ADMIN_USERNAME, True)


def test_first_login_has_to_change_the_password(client, users, monkeypatch):
    monkeypatch.setattr(users_module, "generate_password", lambda: "generated-password")
    users.ensure_admin()

    token = log_in(client, ADMIN_USERNAME, "generated-password")
    assert client.get("/auth/me", headers=bearer(token)).json() == {
        "id": users.user_for_token(token).id, "username": ADMIN_USERNAME, "must_change_password": True,
        "expires_at": None,
    }
    changed = client.post("/auth/password", headers=bearer(token),
                          json={"current_password": "generated-password", "new_password": NEW_PASSWORD})
    assert changed.status_code == 200
    assert changed.json()["must_change_password"] is False
    assert client.get("/auth/me", headers=bearer(token)).json()["must_change_password"] is False

    old = client.post("/auth/login", json={"username": ADMIN_USERNAME, "password": "generated-password"})
    assert (old.status_code, old.json()) == (401, {"detail": "Wrong username or password"})
    log_in(client, ADMIN_USERNAME, NEW_PASSWORD)


def test_wrong_credentials_are_refused_the_same_way(client, alice):
    for username, password in [("alice", "wrong password"), ("nobody", PASSWORD)]:
        response = client.post("/auth/login", json={"username": username, "password": password})
        assert (response.status_code, response.json()) == (401, {"detail": "Wrong username or password"})


def test_requests_without_a_valid_session_are_refused(client, alice):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers=bearer("made-up-token")).status_code == 401
    assert client.post("/auth/logout").status_code == 401


def test_logout_ends_the_session(client, alice):
    token = log_in(client)
    assert client.post("/auth/logout", headers=bearer(token)).status_code == 204
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_expired_sessions_are_refused(client, users, db_sessions, alice):
    token = log_in(client)
    with db_sessions.begin() as session:
        session.execute(update(SessionRow).values(expires_at=func.now()))
    assert client.get("/auth/me", headers=bearer(token)).status_code == 401


def test_changing_the_password_ends_other_sessions(client, alice):
    current, other = log_in(client), log_in(client)
    changed = client.post("/auth/password", headers=bearer(current),
                          json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert changed.status_code == 200
    assert client.get("/auth/me", headers=bearer(current)).status_code == 200
    assert client.get("/auth/me", headers=bearer(other)).status_code == 401


@pytest.mark.parametrize(("current", "new", "status", "detail"), [
    ("wrong password", NEW_PASSWORD, 401, "The current password is wrong"),
    (PASSWORD, "short", 400, "The new password must be at least 12 characters"),
    (PASSWORD, PASSWORD, 400, "The new password must be different from the current one"),
])
def test_bad_password_changes_are_refused(client, users, alice, current, new, status, detail):
    token = log_in(client)
    response = client.post("/auth/password", headers=bearer(token),
                           json={"current_password": current, "new_password": new})
    assert (response.status_code, response.json()) == (status, {"detail": detail})
    # Nothing changed.
    assert users.login("alice", PASSWORD).user.username == "alice"


def test_usernames_are_unique(users, alice):
    with pytest.raises(ValueError, match="already exists"):
        users.create_user("alice", NEW_PASSWORD)


def test_login_request_is_validated(client):
    assert client.post("/auth/login", json={"username": "alice"}).status_code == 422
    assert client.post("/auth/login", json={"username": "a", "password": "x" * 1025}).status_code == 422


def test_store_raises_authentication_errors(users, alice):
    with pytest.raises(AuthenticationError):
        users.user_for_token("made-up-token")


# Public besides logging in: what kind of deployment this is, which the login page shows.
PUBLIC_PATHS = {"/deployment"}


def protected_routes(app):
    """Every route but logging in and the public ones, from the API schema, with made-up path parameters: the session
    is checked before they are."""
    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/auth") and path not in PUBLIC_PATHS:
            for method in operations:
                yield method.upper(), re.sub(r"\{[^}]+\}", "1", path)


def test_every_route_but_logging_in_needs_a_session(client):
    routes = list(protected_routes(client.app))
    assert len(routes) > 20
    for method, path in routes:
        for headers in ({}, bearer("made-up-token")):
            response = client.request(method, path, headers=headers)
            assert response.status_code == 401, (method, path, response.json())


def test_a_generated_password_only_allows_changing_it(client, users, monkeypatch):
    monkeypatch.setattr(users_module, "generate_password", lambda: "generated-password")
    users.ensure_admin()
    token = log_in(client, ADMIN_USERNAME, "generated-password")

    for method, path in protected_routes(client.app):
        response = client.request(method, path, headers=bearer(token))
        assert (response.status_code, response.json()) == (
            403, {"detail": "mythra has to change their password first"}), (method, path)
    assert client.get("/auth/me", headers=bearer(token)).status_code == 200

    client.post("/auth/password", headers=bearer(token),
                json={"current_password": "generated-password", "new_password": NEW_PASSWORD})
    assert client.get("/projects", headers=bearer(token)).json() == []


def test_the_api_schema_stays_open(client):
    # The compose healthcheck reads it, and /docs needs it to show the login form.
    assert client.get("/openapi.json").status_code == 200
