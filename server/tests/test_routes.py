import inspect

from fastapi import UploadFile
from fastapi.routing import APIRoute

from server.api.deps import UploadRoom
from server.api.routes import route_modules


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
