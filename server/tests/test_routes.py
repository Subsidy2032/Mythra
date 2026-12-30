import inspect
from typing import get_args

import pytest
from fastapi import UploadFile
from fastapi.routing import APIRoute

from server.api.deps import SceneNumber, UploadRoom
from server.api.routes import route_modules
from server.api.routes.assets import LOCATION_SET
from server.api.routes.scenes import SCENE, SLOT


def test_every_route_module_is_in_the_app(client):
    paths = client.app.openapi()["paths"]
    modules = route_modules()
    assert {module.__name__.rsplit(".", 1)[1] for module in modules} >= {"auth", "projects", "scenes"}
    for module in modules:
        for route in module.router.routes:
            assert route.path in paths, (module.__name__, route.path)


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
    assert (largest.status_code, largest.json()) == (404, {"detail": f"Project {project_id!r} has no scene 2147483647"})
    # One past it would fail in the database, so it's refused as a scene that isn't a number is, and so is one below
    # 1, where a project starts counting its scenes.
    for problem, written in (("less_than_equal", ("2147483648", "9" * 30)), ("greater_than_equal", ("0", "-1"))):
        for scene in written:
            refused = ask(client, project_id, method, path, scene)
            assert refused.status_code == 422, scene
            # A check that reads the scene too (OutputFree and the like) says the same of it, so it can be there twice.
            problems = {(each["type"], tuple(each["loc"])) for each in refused.json()["detail"]}
            assert problems == {(problem, place)}, scene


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
    # 33 routes, and the 8 checks on them that read the scene (6 OutputFree, StagingFree, SceneFree).
    assert len(readers) == 41
