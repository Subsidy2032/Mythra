from server.api.routes import route_modules


def test_every_route_module_is_in_the_app(client):
    paths = client.app.openapi()["paths"]
    modules = route_modules()
    assert {module.__name__.rsplit(".", 1)[1] for module in modules} >= {"auth", "projects", "scenes"}
    for module in modules:
        for route in module.router.routes:
            assert route.path in paths, (module.__name__, route.path)


def test_only_logging_in_is_public():
    assert [module.__name__ for module in route_modules() if getattr(module, "PUBLIC", False)] == [
        "server.api.routes.auth"
    ]
