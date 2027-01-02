import json
import re

import pytest
from conftest import not_storable
from fastapi.testclient import TestClient
from sqlalchemy import func, update

from server.api.app import create_app
from server.api.deps import UNSTORABLE_TEXT
from server.auth import users as users_module
from server.auth.users import ADMIN_USERNAME, AuthenticationError, hash_password, verify_password
from server.db.tables import SessionRow
from server.production import failures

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


JSON = {"Content-Type": "application/json"}


def test_a_login_with_text_the_database_cant_hold_is_refused_before_anyone_is_looked_up(
    client, users, alice, monkeypatch, caplog
):
    caplog.set_level("WARNING", logger="server")
    monkeypatch.setattr(failures, "new_reference", lambda: "abc123")
    looked_up = []
    login = users.login
    monkeypatch.setattr(users, "login", lambda *given: looked_up.append(given) or login(*given))

    # A NUL, which the database can't be asked for: in the username, where alice's own comes before it, and in the
    # password, which is only hashed, since the rule is every text's.
    for sent, field in (
        ({"username": "alice\x00", "password": PASSWORD}, "username"),
        ({"username": "\x00", "password": PASSWORD}, "username"),
        ({"username": "alice", "password": PASSWORD + "\x00"}, "password"),
    ):
        refused = client.post("/auth/login", json=sent)
        assert (refused.status_code, refused.json()) == (
            422, {"detail": not_storable("body", field), "more": 0, "ref": "abc123", "outdated": False}), sent
    # Half of a surrogate pair, which JSON can write alone and which isn't a character: in a value, and in a name,
    # which the answer doesn't repeat.
    for sent, place in (
        (rb'{"username": "alice\ud800", "password": "p"}', ("body", "username")),
        (rb'{"username": "alice", "password": "\udfff"}', ("body", "password")),
        (rb'{"alice\ud800": 1}', ("body", "[key]")),
    ):
        refused = client.post("/auth/login", content=sent, headers=JSON)
        assert (refused.status_code, refused.json()["detail"]) == (422, not_storable(*place)), sent
    assert looked_up == []
    # The log says where each was, and never the text.
    assert [(record.getMessage(), record.fields["path"]) for record in caplog.records] == [
        ("request refused", "/auth/login")] * 6
    assert [record.fields["error"] for record in caplog.records] == [
        f"body.{name}: {UNSTORABLE_TEXT}" for name in ("username", "username", "password", "username", "password",
                                                       "[key]")
    ]

    # A username too long for an account is refused as it was, by the field's own rule.
    long = client.post("/auth/login", json={"username": "a" * 65, "password": PASSWORD})
    assert (long.status_code, long.json()["detail"][0]["type"]) == (422, "string_too_long")
    # A NUL's escape typed out, in six characters, is text like any other: nobody's username.
    typed = client.post("/auth/login", json={"username": "alice\\u0000", "password": PASSWORD})
    assert (typed.status_code, typed.json()) == (401, {"detail": "Wrong username or password"})
    assert looked_up == [("alice\\u0000", PASSWORD)]
    log_in(client)


def test_a_password_with_text_the_database_cant_hold_isnt_set(client, users, alice):
    token = log_in(client)
    for headers in (bearer(token), {}):
        for sent, field in (
            ({"current_password": PASSWORD, "new_password": NEW_PASSWORD + "\x00"}, "new_password"),
            ({"current_password": PASSWORD + "\x00", "new_password": NEW_PASSWORD}, "current_password"),
        ):
            # The text is looked at before the session is, so it's the answer with no login too.
            refused = client.post("/auth/password", headers=headers, json=sent)
            assert (refused.status_code, refused.json()["detail"]) == (422, not_storable("body", field)), sent
    # Nothing changed.
    assert users.login("alice", PASSWORD).user.username == "alice"
    assert client.get("/auth/me", headers=bearer(token)).status_code == 200


def test_a_login_not_sent_as_json_is_looked_at_all_the_same(client, users, alice):
    asked = []
    login = users.login

    def noting(username, password):
        asked.append(username)
        return login(username, password)

    users.login = noting
    # FastAPI reads a body as JSON only when it's sent as JSON, and hands the route anything else as it came, which the
    # route refuses. The text is looked at before that: a body that reads as JSON is refused for what it holds.
    typed = b'{"username": "alice\\u0000", "password": "p"}'
    for headers in ({"Content-Type": "text/plain"}, {}):
        refused = client.post("/auth/login", content=typed, headers=headers)
        assert (refused.status_code, refused.json()["detail"]) == (422, not_storable("body", "username")), headers
    # One that doesn't read as JSON at all, or is nested deeper than it can be read, is left to the route, which
    # refuses it as it always did: nothing here fails for it.
    for unreadable in (b"alice\x00", b"[" * 20_000, b""):
        left = client.post("/auth/login", content=unreadable, headers={"Content-Type": "text/plain"})
        assert left.status_code in (400, 422), unreadable[:10]
        assert "text_not_storable" not in left.text, unreadable[:10]
    assert asked == []
    assert log_in(client)


def test_a_login_that_isnt_sent_as_json_is_refused_whatever_bytes_it_is(client, users, alice):
    typed = json.dumps({"username": "alice", "password": PASSWORD}).encode()
    # A route that takes JSON gets a body sent as anything else as it came, and refuses it: bytes that aren't text,
    # which no answer could repeat, and a login typed out, whose password none should.
    for headers in ({"Content-Type": "text/plain"}, {"Content-Type": "application/octet-stream"}, {}):
        for sent in (b"\xff", typed):
            # Starting as a guest reads its body before it says this isn't a demo.
            for path in ("/auth/login", "/auth/guest"):
                refused = client.post(path, content=sent, headers=headers)
                assert refused.status_code == 422, (headers, sent, refused.content)
                assert [(each["type"], each["loc"], sorted(each)) for each in refused.json()["detail"]] == [
                    ("model_attributes_type", ["body"], ["loc", "msg", "type"])]
                assert PASSWORD.encode() not in refused.content
    # Sent as JSON, bytes that aren't text are a body that can't be read, which FastAPI answers itself.
    unread = client.post("/auth/login", content=b"\xff", headers=JSON)
    assert (unread.status_code, unread.json()) == (400, {"detail": "There was an error parsing the body"})
    log_in(client)


def test_a_login_nested_deeper_than_python_calls_is_refused_like_any_other(client, alice):
    # Lists inside each other where the whole login goes, as its username, and in a field the API doesn't know.
    logins = (b"%s", b'{"username": %s, "password": "p"}', b'{"x": %s}')

    def nested(login: bytes, depth: int):
        return client.post("/auth/login", content=login % (b"[" * depth + b"]" * depth), headers=JSON)

    shallow = [nested(login, 1).json()["detail"] for login in logins]
    assert [[(each["type"], each["loc"], sorted(each)) for each in detail] for detail in shallow] == [
        [("model_attributes_type", ["body"], ["loc", "msg", "type"])],
        [("string_type", ["body", "username"], ["loc", "msg", "type"])],
        [("missing", ["body", "username"], ["loc", "msg", "type"]),
         ("missing", ["body", "password"], ["loc", "msg", "type"]),
         ("extra_forbidden", ["body", "x"], ["loc", "msg", "type"])],
    ]
    # However deep they go, the answer is the same, since it repeats none of them: under the depth Python's calls go
    # to, about it, and well past it.
    for depth in (990, 1000, 5000):
        for login, detail in zip(logins, shallow, strict=True):
            refused = nested(login, depth)
            assert (refused.status_code, refused.json()["detail"]) == (422, detail), (depth, login)
    # Too deep for the body to be read as JSON at all, which FastAPI answers itself.
    for login in logins:
        unread = nested(login, 200_000)
        assert (unread.status_code, unread.json()) == (400, {"detail": "There was an error parsing the body"})
    log_in(client)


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
