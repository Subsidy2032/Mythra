"""Text the database can't hold (a NUL, half of a surrogate pair) is refused wherever a request has it, before
anything of the request is read (require_storable_text in server/api/deps.py). The same on every route is in
test_routes.py, a login's in test_auth.py and a demo's guests' in test_demo.py."""

from conftest import not_storable, script_dict, shot, wav
from fastapi.testclient import TestClient

from server.api.deps import KEY, unstorable_place

JSON = {"Content-Type": "application/json"}


def test_text_the_database_cant_hold_is_found_wherever_a_value_has_it():
    assert KEY == "[key]"
    for value, place in (
        ("a\x00", ()),
        (["fine", "\x00"], (1,)),
        ({"a": ["x", {"b": "\x00"}]}, ("a", 1, "b")),
        # A name that has it stands as "[key]", and isn't repeated.
        ({"a": {"k\x00": 1}}, ("a", "[key]")),
        ({"\ud800": {"b": "\x00"}}, ("[key]",)),
        # The first, in the order it was sent: a mapping's names before what's under them.
        ({"a": ["\x00"], "b": "\x00"}, ("a", 0)),
        ({"a": {"b": {"c": "\x00"}}, "d": "\x00"}, ("a", "b", "c")),
        ({"a": ["fine", {"b": "\x00"}], "c\x00": 1}, ("[key]",)),
        ([[], {}, "", ["fine", "\x00", "\x00"]], (3, 1)),
        # Half of a surrogate pair, either half, wherever it stands in the text.
        ("\ud800", ()),
        ("\udfff", ()),
        ({"line": "Hello \udc00 there"}, ("line",)),
    ):
        assert unstorable_place(value) == place, value
    # Any other text is text: a line break, a tab, other control characters, a NUL's escape typed out, an emoji
    # (a whole pair once it's read) and the last character before the pairs' halves and the first after. What isn't
    # text has none.
    for value in ("", "line\nbreak\ttab", "\x01\x1b\x7f", "\\u0000", "%00", "😀", "\ud7ff\ue000\uffff", 42, None, True,
                  1.5, [], {}, {"a": [1, None, {"b": "fine"}], "c": 2.5}):
        assert unstorable_place(value) is None, value


def test_a_value_nested_deeper_than_python_calls_is_looked_through():
    for depth in (5_000, 100_000):
        bad, fine = "\x00", "fine"
        for _ in range(depth):
            bad, fine = [bad], [fine]
        assert unstorable_place(bad) == (0,) * depth
        assert unstorable_place(fine) is None
    # Mappings as deep, each with something beside the next that's looked at after it.
    deep = "\x00"
    for _ in range(5_000):
        deep = {"in": deep, "beside": "fine"}
    assert unstorable_place(deep) == ("in",) * 5_000


def requests_with_a_nul(project: str) -> list[tuple[str, str, dict, tuple]]:
    """Requests whose text reached the database with a NUL in it and failed there, as (method, path, the rest of the
    request, where the NUL is): text that's saved, text that's looked up or deleted by, and text in a JSON column. The
    last four never reached it, since something else of theirs was answered first (a platform that no client runs, a
    shot that isn't in the script, a status that isn't one): they're refused for the text all the same."""
    script = script_dict(shots=[shot(line="Hello\x00")])
    track = {"file": ("jingle.wav", wav(1.0), "audio/wav")}
    return [
        # Text a body saves.
        ("POST", "/projects", {"json": {"title": "Night\x00 Signal", "premise": "A test."}}, ("body", "title")),
        ("POST", "/projects", {"json": {"title": "Night Signal", "premise": "A\x00 test."}}, ("body", "premise")),
        ("PATCH", project, {"json": {"title": "\x00"}}, ("body", "title")),
        ("POST", project + "/characters", {"json": {"name": "Zo\x00", "description": "A pilot"}}, ("body", "name")),
        ("POST", project + "/characters", {"json": {"name": "Zoe", "description": "\x00"}}, ("body", "description")),
        ("PATCH", project + "/characters/hero", {"json": {"description": "Tired\x00"}}, ("body", "description")),
        ("PUT", project + "/scenes/1/direction", {"json": {"direction": "Rain\x00"}}, ("body", "direction")),
        ("PUT", project + "/scenes/1/script", {"json": script}, ("body", "shots", 0, "line")),
        ("POST", project + "/documents", {"json": {"name": "Brief", "text": "Sell\x00 it"}}, ("body", "text")),
        # A run's shot and effect, saved with the job.
        ("POST", project + "/scenes/1/jobs", {"json": {"step": "voice", "shot": "\x00"}}, ("body", "shot")),
        ("POST", project + "/scenes/1/jobs", {"json": {"step": "sound_effect", "shot": "shot_01", "effect": "\x00"}},
         ("body", "effect")),
        # A bible entry's ID, looked up for its job.
        ("POST", project + "/assets/character/%00/jobs", {}, ("path", "asset_id")),
        # What the settings' DELETEs name.
        ("DELETE", "/settings/prices/platforms/%00", {}, ("path", "platform")),
        ("DELETE", "/settings/limits/groups/%00", {}, ("path", "group")),
        ("DELETE", "/settings/limits/models/kit/%00", {}, ("path", "model_id")),
        ("DELETE", "/settings/prices/models/kit/%00", {}, ("path", "model_id")),
        # A voice's platform and its ID, the narrator's and a character's: a name and a value of a JSON column.
        ("PUT", project + "/narrator/voices/%00", {"json": {"voice_id": "kit-voice"}}, ("path", "platform")),
        ("PUT", project + "/narrator/voices/kit", {"json": {"voice_id": "\x00"}}, ("body", "voice_id")),
        ("PUT", project + "/characters/hero/voices/%00", {"json": {"voice_id": "kit-voice"}}, ("path", "platform")),
        ("PUT", project + "/characters/hero/voices/kit", {"json": {"voice_id": "\x00"}}, ("body", "voice_id")),
        # A form's field, beside its file.
        ("POST", project + "/tracks", {"data": {"name": "Jingle\x00"}, "files": track}, ("body", "name")),
        # A mapping's name, and a query's value, alone and among several.
        ("PUT", "/settings/prices/platforms/kit", {"json": {"billing": "allowance", "plan_prices": {"\x00": 1}}},
         ("body", "plan_prices", "[key]")),
        ("PUT", project + "/scenes/1/slots/lipsync/settings",
         {"params": {"shot": "shot_01"}, "json": {"speaker": {"x\x00": 0}}}, ("body", "speaker", "[key]")),
        ("GET", project + "/scenes/1/slots/voice", {"params": {"shot": "\x00"}}, ("query", "shot")),
        ("GET", project + "/jobs", {"params": {"status": ["queued", "\x00"]}}, ("query", "status")),
    ]


def test_text_with_a_nul_is_refused_where_it_failed_in_the_database(client, project_id):
    project = f"/projects/{project_id}"
    assert client.post(project + "/scenes", json={}).json() == {"number": 1}
    hero = client.post(project + "/characters", json={"name": "Hero", "description": "A tired traveller"})
    assert (hero.status_code, hero.json()["id"]) == (201, "hero")
    before = client.get(project).json()
    scene = client.get(project + "/scenes/1").json()

    for method, path, rest, place in requests_with_a_nul(project):
        refused = client.request(method, path, **rest)
        assert refused.status_code == 422, (method, path, refused.json())
        # Where it is, and nothing of what was sent.
        assert refused.json()["detail"] == not_storable(*place), (method, path)
        assert refused.json()["outdated"] is False

    # Nothing was saved, queued or deleted.
    assert client.get(project).json() == before
    assert client.get(project + "/scenes/1").json() == scene
    assert [each["id"] for each in client.get("/projects").json()] == [project_id]
    assert client.get(project + "/jobs").json() == []


def test_any_other_text_is_saved_as_its_sent(client, project_id):
    project = f"/projects/{project_id}"
    # Line breaks, a tab, a NUL's escape typed out in six characters, another control character, an emoji.
    description = "line\nbreak\ttab \\u0000 \x01 😀"
    added = client.post(project + "/characters", json={"name": "Hero", "description": description})
    assert (added.status_code, added.json()["description"]) == (201, description)
    assert client.get(project).json()["characters"][0]["description"] == description
    # A whole surrogate pair in JSON is one character, as json reads it.
    film = client.post("/projects", content=rb'{"title": "Film \ud83d\ude00", "premise": "A test."}', headers=JSON)
    assert (film.status_code, film.json()["title"]) == (201, "Film 😀")
    # A JSON column takes the same.
    voice = "calm\\u0000\n\x01😀"
    assert client.put(project + "/narrator/voices/kit", json={"voice_id": voice}).status_code == 204
    assert client.get(project).json()["narrator_voices"] == {"kit": voice}
    # "%00" as text is no NUL: an entry that isn't there. (The tests' client decodes a path twice, where a server
    # does once, so the text's "%" is written "%2525" here.)
    missing = client.post(project + "/assets/character/%252500/jobs")
    assert (missing.status_code, missing.json()) == (400, {"detail": "No character '%00' in the bible"})
    # Neither is an ID longer than any entry's, which is only compared with the entries there are.
    long = client.post(project + f"/assets/character/{'a' * 65}/jobs")
    assert (long.status_code, long.json()) == (400, {"detail": f"No character '{'a' * 65}' in the bible"})


def test_who_asks_and_for_which_project_comes_before_the_text(client, project_id, users):
    title = {"title": "\x00", "premise": "A test."}
    with TestClient(client.app) as visitor:
        # A visitor isn't told anything of what they sent.
        for refused in (visitor.post("/projects", json=title), visitor.get(f"/projects/{project_id}?shot=%00"),
                        visitor.get("/jobs/%00"), visitor.patch("/projects/%00", json=title)):
            assert (refused.status_code, refused.json()) == (401, {"detail": "Not logged in"})
        # Neither is a user who has yet to choose their password.
        users.create_user("newcomer", "generated-password", must_change_password=True)
        newcomer = {"Authorization": f"Bearer {users.login('newcomer', 'generated-password').token}"}
        unchosen = visitor.post("/projects", json=title, headers=newcomer)
        assert (unchosen.status_code, unchosen.json()) == (
            403, {"detail": "newcomer has to change their password first"})
    # A project's ID with a NUL is a project that isn't there (see IDs in docs/api.md), whatever else the request has.
    for method, path, rest, written in (
        ("PATCH", "/projects/%00", {"json": title}, "\x00"),
        ("POST", "/projects/%00/assets/character/%00/jobs", {}, "\x00"),
        ("GET", f"/projects/{project_id}%00/jobs", {"params": {"status": "\x00"}}, project_id + "\x00"),
    ):
        gone = client.request(method, path, **rest)
        assert (gone.status_code, gone.json()) == (404, {"detail": f"No project {written!r}"}), path
    # In a project that's there, the first place is the one said: the path's, then the query's, then the body's.
    both = client.put(f"/projects/{project_id}/narrator/voices/%00", params={"shot": "\x00"}, json={"voice_id": "\x00"})
    assert both.json()["detail"] == not_storable("path", "platform")
    both = client.put(f"/projects/{project_id}/narrator/voices/kit", params={"shot": "\x00"}, json={"voice_id": "\x00"})
    assert both.json()["detail"] == not_storable("query", "shot")
    # A query's name that has it stands as "[key]" too.
    named = client.get("/projects", params={"a\x00": "1"})
    assert named.json()["detail"] == not_storable("query", "[key]")
