import inspect
import re
from typing import Annotated, Any, Literal, get_args, get_origin
from urllib.parse import quote

import pytest
from conftest import asked_for_a_login, not_storable
from fastapi import UploadFile
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel
from pydantic.types import AllowInfNan

from server.api.deps import SceneNumber, UploadRoom
from server.api.routes import route_modules
from server.api.routes.assets import ASSET, LOCATION_SET
from server.api.routes.scenes import SCENE, SLOT
from server.api.routes.trash import TRASHED_SCENE
from server.api.routes.trashed_projects import TRASHED_PROJECT
from server.api.schemas import PlanIn, SceneEdit
from server.production.models import BedEdit, Record, Script, Take
from server.production.pipeline import STEPS_BY_NAME


def test_every_route_module_is_in_the_app(client):
    paths = client.app.openapi()["paths"]
    modules = route_modules()
    assert {module.__name__.rsplit(".", 1)[1] for module in modules} >= {"auth", "projects", "scenes"}
    for module in modules:
        for route in module.router.routes:
            assert route.path_format in paths, (module.__name__, route.path)


def test_only_logging_in_and_what_comes_before_it_are_public():
    assert [module.__name__ for module in route_modules() if getattr(module, "PUBLIC", False)] == [
        "server.api.routes.auth", "server.api.routes.deployment",
    ]


def test_a_demo_leaves_out_only_whoever_runs_mythras_routes():
    assert [module.__name__ for module in route_modules() if getattr(module, "DEPLOYMENT_ONLY", False)] == [
        "server.api.routes.media", "server.api.routes.settings",
    ]


def test_every_upload_checks_a_demos_room():
    uploads = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            parameters = inspect.signature(route.endpoint).parameters.values()
            if any(parameter.annotation is UploadFile for parameter in parameters):
                uploads.append(route.path)
                assert UploadRoom in route.dependencies, route.path
    assert len(uploads) == 8


def scene_routes() -> list[tuple[str, str]]:
    """Every route that reads a scene's number, as (method, path): those with {scene} in their path, and those whose
    function takes a scene otherwise (?scene=)."""
    found = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            if "{scene}" in route.path or "scene" in inspect.signature(route.endpoint).parameters:
                found += [(method, route.path) for method in sorted(route.methods or ())]
    return found


SCENE_ROUTES = scene_routes()
# What each of them is sent besides its scene, so that the scene is all there is to refuse: a body that fits, the shot
# a route asks for. The scene is looked for before anything else of these, so none of it has to be there.
SHOT = {"params": {"shot": "shot_01"}}
SCENE_REQUESTS: dict[tuple[str, str], dict] = {
    ("GET", SCENE): {},
    ("DELETE", SCENE): {},
    ("PUT", SCENE + "/place"): {"json": {"after": None}},
    ("PUT", SCENE + "/direction"): {"json": {"direction": "Rain"}},
    ("PUT", SCENE + "/target-length"): {"json": {"target_seconds": 30}},
    ("PUT", SCENE + "/edges"): {"json": {"opening": {}, "ending": {}}},
    ("PUT", SCENE + "/cuts/{shot}"): {"json": {"kind": "dissolve"}},
    ("PUT", SCENE + "/editing"): {"json": {"editing": {}}},
    ("GET", SCENE + "/timeline"): {},
    ("GET", SCENE + "/length"): {},
    ("GET", SCENE + "/status"): {},
    ("GET", SCENE + "/next"): {},
    ("GET", SCENE + "/script"): {},
    ("PUT", SCENE + "/script"): {"json": {"summary": "", "shots": []}},
    ("GET", SCENE + "/staging"): {},
    ("PUT", SCENE + "/staging"): {"json": {"location": "town"}},
    ("GET", SCENE + "/staging/parts"): {},
    ("POST", SCENE + "/staging/check"): {"json": {"location": "town"}},
    ("GET", SCENE + "/shots/{shot}/view"): {},
    ("GET", SLOT): {},
    ("POST", SLOT + "/takes"): {"files": {"file": ("take.png", b"a picture", "image/png")}},
    ("POST", SLOT + "/crops"): {"json": {"take": 1, "crop": {"x": 0.25, "y": 0.25, "width": 0.5}}},
    ("POST", SLOT + "/changes"): {"json": {"take": 1, "change": "Remove the water"}},
    ("GET", SLOT + "/change-references"): {},
    ("GET", SLOT + "/dependents"): {},
    ("GET", SCENE + "/slots/lipsync/speaker"): SHOT,
    ("GET", SCENE + "/slots/keyframe/crop"): SHOT,
    ("PUT", SLOT + "/selected"): {"json": {"take": 1}},
    ("POST", SLOT + "/accept"): {},
    ("PUT", SLOT + "/seed"): {"json": {"seed": 7}},
    ("PUT", SLOT + "/settings"): {"json": {}},
    ("GET", SLOT + "/file"): {},
    ("GET", SCENE + "/costs"): {},
    ("GET", SLOT + "/costs"): {},
    ("POST", SCENE + "/jobs"): {"json": {"action": "run_all"}},
    ("GET", LOCATION_SET + "/view"): {},
    ("POST", TRASHED_SCENE + "/restore"): {},
    ("DELETE", TRASHED_SCENE): {},
}


def ask(client, project_id, method, path, scene):
    """Ask a route for a scene by this number, in its path or else as ?scene=."""
    request = SCENE_REQUESTS[method, path]
    params = dict(request.get("params", {}))
    if "{scene}" not in path:
        params["scene"] = scene
    url = path.format(project_id=project_id, scene=scene, step="voice", shot="shot_01", location_id="town")
    return client.request(method, url, **{**request, "params": params})


@pytest.mark.parametrize(("method", "path"), SCENE_ROUTES, ids=[f"{method} {path}" for method, path in SCENE_ROUTES])
def test_a_scene_number_is_a_number_a_scene_can_have(client, project_id, method, path):
    assert (method, path) in SCENE_REQUESTS, "Say what this route is sent besides its scene, in SCENE_REQUESTS"
    place = ("path" if "{scene}" in path else "query", "scene")
    # The largest number the database can give a scene is asked of it, and no scene has it.
    largest = ask(client, project_id, method, path, 2**31 - 1)
    # (The trash is asked for one of its own scenes.)
    missing = f"Project {project_id!r} has no such scene"
    if path.startswith(TRASHED_SCENE):
        missing = "That scene isn't in the trash"
    assert (largest.status_code, largest.json()) == (404, {"detail": missing})
    # One past it would fail in the database, so it's refused as a scene that isn't a number is, and so is one below
    # 1, where a project starts counting its scenes.
    for problem, written in (("less_than_equal", ("2147483648", "9" * 30)), ("greater_than_equal", ("0", "-1"))):
        for scene in written:
            refused = ask(client, project_id, method, path, scene)
            assert refused.status_code == 422, scene
            # A check that reads the scene too (OutputFree and the like) says the same of it, so it can be there twice.
            problems = {(each["type"], tuple(each["loc"])) for each in refused.json()["detail"]}
            assert problems == {(problem, place)}, scene


def test_a_scene_in_the_trash_is_one_that_isnt_there_on_every_route(client, pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.delete_scene(project_id, scene)
    for method, path in SCENE_ROUTES:
        # The trash's own routes are where it is.
        if not path.startswith(TRASHED_SCENE):
            response = ask(client, project_id, method, path, scene)
            assert (response.status_code, response.json()) == (
                404, {"detail": f"Project {project_id!r} has no such scene"}), (method, path)
    assert [each.number for each in pipeline.trashed_scenes(project_id)] == [scene]


def test_every_route_that_reads_a_scene_number_is_asked_for_one():
    # A route under /scenes/{...} names its scene as the others do, or scene_routes wouldn't find it.
    for module in route_modules():
        for route in module.router.routes:
            assert "/scenes/{" not in route.path or "/scenes/{scene}" in route.path, route.path
    assert set(SCENE_REQUESTS) == set(SCENE_ROUTES)


def test_a_scene_number_is_read_as_one_type():
    readers = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            checks = [check.dependency for check in route.dependencies if check.dependency is not None]
            for reads in (route.endpoint, *checks):
                scene = inspect.signature(reads).parameters.get("scene")
                if scene is not None:
                    readers.append((route.path, reads.__name__))
                    assert scene.annotation is SceneNumber or SceneNumber in get_args(scene.annotation), readers[-1]
    # 38 routes, and the 7 checks on them that read the scene (6 OutputFree, StagingFree).
    assert len(readers) == 45


def project_routes() -> list[tuple[str, str]]:
    """Every route under a project, as (method, path): those with {project_id} in their path."""
    found = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            if "{project_id}" in route.path:
                found += [(method, route.path) for method in sorted(route.methods or ())]
    return found


PROJECT_ROUTES = project_routes()
# What stands for the rest of such a path. The project is looked at before anything else, so none of it has to be
# there. A path parameter that isn't here is a KeyError, so a new one can't be left out of the walks unseen.
REST_OF_PATH = {
    "scene": 1, "step": "voice", "shot": "shot_01", "kind": "character", "asset_id": "hero", "image_id": "side",
    "character_id": "hero", "location_id": "town", "prop_id": "cup", "document_id": "brief", "track_id": "theme",
    "graphic_id": "logo", "platform": "kit", "model_type": "image",
}
# Text that no project's ID can be: a NUL, which the database can't be asked for, alone and after the ID of the
# project that's there, and one character more than an ID has.
NOT_IDS = ("\x00", "test-movie\x00", "a" * 65)


def under(path: str, project: str) -> str:
    """A route's path under the project this text names, every character of it encoded as a client sends it."""
    return path.format(project_id=quote(project, safe=""), **REST_OF_PATH)


def test_text_no_projects_id_can_be_is_a_project_that_isnt_there_on_every_route(statements, client, project_id):
    assert project_id == "test-movie"
    # All that the database is asked for such a request is who's logged in, as it is for /auth/me.
    statements.clear()
    assert client.get("/auth/me").status_code == 200
    login = list(statements)
    assert len(login) == 1
    for method, path in PROJECT_ROUTES:
        for written in NOT_IDS:
            statements.clear()
            # Sent with nothing else a route needs (a body, ?shot=): the project is answered for first. A text that
            # reached the database would fail there (the NUL: the tests' client raises it), or be looked up.
            response = client.request(method, under(path, written))
            answer = (response.status_code, response.json())
            assert answer == (404, {"detail": f"No project {written!r}"}), (method, path, written)
            assert statements == login, (method, path, written)


@pytest.mark.parametrize("project", ["no-such-film", "test-movie"])
def test_a_project_that_isnt_there_or_is_in_the_trash_is_a_404_on_every_route(client, pipeline, project_id, project):
    # All it takes for a route to find something: a scene, and a job.
    pipeline.new_scene(project_id)
    assert client.post(f"/projects/{project_id}/scenes/1/jobs", json={"action": "run_all"}).status_code == 202
    assert client.delete(f"/projects/{project_id}").status_code == 204
    for method, path in PROJECT_ROUTES:
        # The trash's own routes are where it is.
        if not path.startswith(TRASHED_PROJECT):
            # Sent with nothing else a route needs: the project is answered for before that's missed.
            response = client.request(method, under(path, project))
            answer = (response.status_code, response.json())
            assert answer == (404, {"detail": f"No project {project!r}"}), (method, path)
    assert [each.id for each in pipeline.trashed_projects()] == [project_id]


def test_a_job_of_a_project_in_the_trash_is_one_that_isnt_there_on_every_route(client, pipeline, queue, project_id):
    pipeline.new_scene(project_id)
    job = queue.enqueue_run(project_id, 1, "run_all").id
    routes = [(method, path) for method, path, _ in ROUTES if "{job_id}" in path]
    assert len(routes) == 2
    assert client.get(f"/jobs/{job}").status_code == 200
    pipeline.delete_project(project_id)
    for method, path in routes:
        for number in (job, 2**31 - 1):
            response = client.request(method, path.format(job_id=number))
            assert (response.status_code, response.json()) == (404, {"detail": f"No job {number}"}), (method, path)
        # What's no job's number is refused as it was.
        assert client.request(method, path.format(job_id="abc")).status_code == 422, (method, path)


def test_what_reaches_a_project_without_the_check_that_its_there():
    # The check (ProjectThere) goes by the project or the job in a route's path. What it doesn't see is listed here, so
    # a new route that reaches a project otherwise is one to consider: it has to answer for one in the trash as for one
    # that isn't there.
    assert [module.__name__ for module in route_modules() if getattr(module, "REACHES_TRASH", False)] == [
        "server.api.routes.trashed_projects"]
    by_module: dict[str, set[str]] = {}
    in_bodies = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            if not {"{project_id}", "{job_id}"} & set(re.findall(r"\{\w+\}", route.path)):
                by_module.setdefault(module.__name__.rsplit(".", 1)[1], set()).add(route.path)
            for body in route.dependant.body_params:
                for model in held(body.field_info.annotation):
                    fields = getattr(model, "model_fields", {})
                    in_bodies += [(route.path, field) for field in fields if "project" in field]
    # The settings, the models, the workflows, the logins and the media files that nothing in the database names are no
    # project's.
    assert {module: paths for module, paths in by_module.items()
            if module not in ("auth", "deployment", "media", "models", "settings", "workflows")} == {
        # The list, which leaves them out, creating one, and what any project can hold.
        "projects": {"/projects", "/project-rules"},
        # It names one in its body, and loads it before anything is asked of a model.
        "suggestions": {"/suggestions"},
        "trashed_projects": {"/trash/projects"},
    }
    assert in_bodies == [("/suggestions", "project_id")]


def read_from_the_query(dependant) -> list[str]:
    """The names a route, or any check under it, reads from the query."""
    names = [field.name for field in dependant.query_params]
    for under_it in dependant.dependencies:
        names += read_from_the_query(under_it)
    return names


def test_every_route_under_a_project_names_it_as_the_checks_read_it():
    # project_in_path and a guest's require_own_project go by the path's project_id: a route that named its project
    # otherwise would be read by neither.
    for module in route_modules():
        for route in module.router.routes:
            under = ("/projects/{project_id}", "/trash/projects/{project_id}")
            assert "/projects/{" not in route.path or route.path.startswith(under), route.path
            # A public module's routes have no checks, so none of them is under a project.
            assert not (getattr(module, "PUBLIC", False) and "{project_id}" in route.path), route.path
            # Nor is a project named beside the path: a project_id that a route or one of its checks took where the
            # path has none would be read from the query, which neither check looks at.
            assert isinstance(route, APIRoute)
            assert "project_id" not in read_from_the_query(route.dependant), route.path
    assert len(PROJECT_ROUTES) == 115


def test_a_project_isnt_looked_at_before_the_login(client, users):
    users.create_user("newcomer", "generated-password", must_change_password=True)
    newcomer = {"Authorization": f"Bearer {users.login('newcomer', 'generated-password').token}"}
    with TestClient(client.app) as visitor:
        for method, path in PROJECT_ROUTES:
            # Who asks comes first, whatever the project's text is: a visitor isn't told that it names no project,
            # and neither is a user who has yet to choose their password.
            unknown = visitor.request(method, under(path, "\x00"))
            assert (unknown.status_code, unknown.json()) == (401, {"detail": "Not logged in"}), (method, path)
            refused = visitor.request(method, under(path, "\x00"), headers=newcomer)
            assert (refused.status_code, refused.json()) == (
                403, {"detail": "newcomer has to change their password first"}), (method, path)


def every_route() -> list[tuple[str, str, bool]]:
    """Every route, as (method, path, whether it's one of a public module's)."""
    found = []
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            # Without what says how a parameter is read ({model_id:path}), as the API's schema has it.
            public = getattr(module, "PUBLIC", False)
            found += [(method, route.path_format, public) for method in sorted(route.methods or ())]
    return found


ROUTES = every_route()
# What stands for the path parameters that no route under a project has, and a job's number.
OTHER_PATHS = {"job_id": 1, "workflow_id": "film", "model_id": "voice-1", "voice_id": "narrator", "group": "sync"}
NUL = quote("a\x00", safe="")


def at(path: str, **written: str) -> str:
    """A route's path in the test project, with what stands for the rest of it, but for the parameters given, which
    are written as given."""
    return path.format(**{"project_id": "test-movie", **REST_OF_PATH, **OTHER_PATHS, **written})


def test_a_nul_in_a_path_is_refused_on_every_route(statements, client, project_id):
    assert project_id == "test-movie"
    login = asked_for_a_login(statements, client)
    places = 0
    for method, path, public in ROUTES:
        # A project's ID with one is a project that isn't there (above); any other parameter with one is refused,
        # in a project that's there, before the route or a check of its own reads it. Sent with nothing else.
        for name in re.findall(r"\{(\w+)\}", path):
            if name != "project_id":
                statements.clear()
                response = client.request(method, at(path, **{name: NUL}))
                answer = (response.status_code, response.json()["detail"])
                assert answer == (422, not_storable("path", name)), (method, path, name)
                assert statements == ([] if public else login), (method, path, name)
                places += 1
    assert places == 144


def test_a_nul_in_a_query_is_refused_on_every_route(statements, client, project_id):
    assert project_id == "test-movie"
    login = asked_for_a_login(statements, client)
    for method, path, public in ROUTES:
        statements.clear()
        # Whether the route reads a query or not, and one by this name or not.
        response = client.request(method, at(path), params={"anything": "\x00"})
        answer = (response.status_code, response.json()["detail"])
        assert answer == (422, not_storable("query", "anything")), (method, path)
        # A public route's is refused before anything is asked: no session is looked at.
        assert statements == ([] if public else login), (method, path)
    assert (len(ROUTES), len([path for _, path, public in ROUTES if public])) == (154, 6)


def test_a_nul_in_a_body_is_refused_on_every_route_that_reads_one(statements, client, project_id):
    assert project_id == "test-movie"
    login = asked_for_a_login(statements, client)
    schema = client.app.openapi()["paths"]
    read = {"application/json": 0, "multipart/form-data": 0}
    for method, path, public in ROUTES:
        body = schema[path][method.lower()].get("requestBody")
        if body is None:
            continue
        [kind] = body["content"]
        read[kind] += 1
        statements.clear()
        # In a field the route doesn't take: the text is looked for before the body is read as what the route takes.
        if kind == "application/json":
            response = client.request(method, at(path), json={"anything": ["\x00"]})
            place = ("body", "anything", 0)
        else:
            file = {"file": ("take.png", b"a picture", "image/png")}
            response = client.request(method, at(path), data={"anything": "\x00"}, files=file)
            place = ("body", "anything")
        assert (response.status_code, response.json()["detail"]) == (422, not_storable(*place)), (method, path)
        assert statements == ([] if public else login), (method, path)
    # The 8 forms are the uploads (test_every_upload_checks_a_demos_room).
    assert read == {"application/json": 58, "multipart/form-data": 8}


def read_from_the_request(dependant) -> list:
    """The fields a route, or any check under it, reads from the request: its path, query, headers, cookies and
    body."""
    fields = [
        *dependant.path_params, *dependant.query_params, *dependant.header_params, *dependant.cookie_params,
        *dependant.body_params,
    ]
    for under_it in dependant.dependencies:
        fields += read_from_the_request(under_it)
    return fields


def held(annotation) -> list:
    """The types a field's type is made of, however deep: a list's, a mapping's, each of a union's. A model is one of
    them, not opened."""
    if get_origin(annotation) is Annotated:
        return held(get_args(annotation)[0])
    parts = get_args(annotation)
    if get_origin(annotation) is Literal or not parts:
        return [annotation]
    return [each for part in parts for each in held(part)]


def test_every_number_a_request_sends_is_one_there_is():
    models: set[type[BaseModel]] = set()

    def note_models(types: list) -> None:
        for each in types:
            if isinstance(each, type) and issubclass(each, BaseModel) and each not in models:
                models.add(each)
                note_models([inner for field in each.model_fields.values() for inner in held(field.annotation)])

    numbers, free_form = set(), set()
    for module in route_modules():
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            for field in read_from_the_request(route.dependant):
                types = held(field.field_info.annotation)
                note_models(types)
                if float in types:
                    numbers.add((route.path, field.name))
                if Any in types or object in types:
                    free_form.add(route.path)
                # A number read outside a model says so itself: Infinity, -Infinity and "nan" are no number there is.
                assert float not in types or AllowInfNan(False) in field.field_info.metadata, (route.path, field.name)

    # What a request's JSON is read with refuses such a number wherever it has one, by the rule of Body or of Record:
    # a model that was neither would take Infinity where a number only has a lower limit.
    assert {SceneEdit, BedEdit, PlanIn, Script} <= models
    for model in models:
        assert model.model_config.get("allow_inf_nan") is False, model
        for name, field in model.model_fields.items():
            # Nor does a field take the rule back for itself, or hold whatever JSON it's sent.
            assert not any(isinstance(rule, AllowInfNan) for rule in field.metadata), (model, name)
            assert not {Any, object} & set(held(field.annotation)), (model, name)
    # Only a take saved before an upload's length was held to one does (see Take.duration_seconds), and no request
    # is read as one.
    assert Take not in models

    # The numbers read outside a model: a new one is added here once it's seen to refuse them.
    assert numbers == {("/media/orphans", "min_age_hours"), (SLOT + "/takes", "duration_seconds")}
    # And the bodies that are any JSON: a step's settings, which are read with the step's own model before they're
    # saved (Pipeline._set_settings).
    assert free_form == {SLOT + "/settings", ASSET + "/settings"}
    settings = {step.NAME: step.SETTINGS for step in STEPS_BY_NAME.values() if step.SETTINGS is not None}
    assert set(settings) == {"keyframe", "lipsync", "set", "staging"}
    for model in settings.values():
        assert issubclass(model, Record) and model.model_config.get("allow_inf_nan") is False, model
