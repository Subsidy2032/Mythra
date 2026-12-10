"""The settings routes (server/api/routes/settings.py)."""

from conftest import KIT_PLATFORM, kit_project

from server.constants.ai_platforms import Model, ModelType


def defaults(client) -> dict[str, str | None]:
    return {
        each["type"]: each["model"] and f"{each['model']['platform']}/{each['model']['id']}"
        for each in client.get("/settings/default-models").json()
    }


# Default models


def test_every_type_has_its_default(client, store):
    catalog = store.load_catalog()

    shown = defaults(client)

    assert list(shown) == [model_type.value for model_type in ModelType]
    assert shown == {model_type.value: str(catalog.default_model(model_type)) for model_type in ModelType}


def test_choosing_a_default(client, store, kit_catalog):
    chosen = client.put("/settings/default-models/video", json={"platform": KIT_PLATFORM, "model_id": "kit-video"})

    assert chosen.status_code == 200
    assert chosen.json()["model"]["id"] == "kit-video"
    assert chosen.json()["model"]["is_default"] is True
    assert chosen.json()["model"]["unavailable"] is None
    assert defaults(client)["video"] == "kit/kit-video"
    videos = client.get("/models", params={"type": "video"}).json()
    assert [model["id"] for model in videos if model["is_default"]] == ["kit-video"]


def test_a_new_default_is_for_new_projects_only(client, pipeline, kit_catalog):
    before = kit_project(pipeline, "Before")
    kept = pipeline.load_project(before).model_choices["video"]

    client.put("/settings/default-models/video", json={"platform": KIT_PLATFORM, "model_id": "kit-video-basic"})
    after = client.post("/projects", json={"title": "After", "premise": "Later"})

    assert pipeline.load_project(before).model_choices["video"] == kept
    assert pipeline.load_project(after.json()["id"]).model_choices["video"].model_id == "kit-video-basic"


def test_a_default_must_be_of_its_type_and_able_to_run(client, store, kit_catalog):
    store.add_model(Model("no-client", "some-video", ModelType.VIDEO))
    store.add_model(Model(KIT_PLATFORM, "kit-video-old", ModelType.VIDEO, retired=True))
    before = defaults(client)

    def choose(model_type, platform, model_id):
        response = client.put(f"/settings/default-models/{model_type}", json={"platform": platform,
                                                                              "model_id": model_id})
        return response.status_code, response.json()["detail"]

    assert choose("video", KIT_PLATFORM, "kit-text") == (400, "The default video model needs a video model, not text")
    assert choose("video", KIT_PLATFORM, "kit-video-old") == (400, "kit/kit-video-old is retired")
    assert choose("video", "no-client", "some-video") == (400, "No client registered for no-client/video")
    assert choose("video", KIT_PLATFORM, "nope")[0] == 404
    assert choose("video", "nowhere", "nope")[0] == 404
    assert client.put("/settings/default-models/smell", json={"platform": KIT_PLATFORM,
                                                              "model_id": "kit-text"}).status_code == 422
    assert defaults(client) == before


def test_a_default_that_cant_run_says_why(client, store):
    store.add_model(Model("no-client", "some-video", ModelType.VIDEO))
    # As the catalog sync keeps a default whose client is gone.
    store.set_default_model("no-client", "some-video")

    video = next(each for each in client.get("/settings/default-models").json() if each["type"] == "video")

    assert video["model"]["unavailable"] == "No client runs no-client/some-video any more"
    unavailable = client.get("/models/unavailable").json()
    assert next(model for model in unavailable if model["id"] == "some-video")["unavailable"] == video["model"][
        "unavailable"]
