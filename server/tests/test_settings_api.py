"""The settings routes (server/api/routes/settings.py)."""

import pytest
from conftest import KIT_PLATFORM, kit_project, make_references
from test_suggestions import DRAFT

from server.catalog_sync import sync_catalog
from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.clients.kling_client.kling_client import KlingClient
from server.clients.local_client import ollama_text
from server.clients.local_client.local_client import LocalClient
from server.clients.local_client.local_text_client import WITHOUT_OLLAMA
from server.clients.usage import Subscription
from server.constants.ai_platforms import Model, ModelType, Platform
from server.costs.plans import Plans
from server.production.models import ModelChoice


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
    assert video["model"]["unavailable_kind"] == "no_client"
    unavailable = client.get("/models/unavailable").json()
    assert next(model for model in unavailable if model["id"] == "some-video")["unavailable"] == video["model"][
        "unavailable"]


DROPPED = {"platform": "mock", "model_id": "old-video"}
NOT_LISTED = "No client runs mock/old-video any more"


@pytest.fixture
def dropped_default(store):
    """A default video model that its client, which still runs others, doesn't list any more, as the catalog sync keeps
    it."""
    store.add_model(Model("mock", "old-video", ModelType.VIDEO, supports_first_frame=True, clip_seconds=(4, 6, 8),
                          aspect_ratios=("16:9",)))
    store.set_default_model("mock", "old-video")


def test_a_default_its_client_dropped_says_so(client, dropped_default):
    assert "old-video" not in {model["id"] for model in client.get("/models").json()}
    [unlisted] = [model for model in client.get("/models/unavailable").json() if model["id"] == "old-video"]
    assert (unlisted["is_default"], unlisted["unavailable"], unlisted["unavailable_kind"]) == (
        True, NOT_LISTED, "no_client",
    )
    [video] = [each["model"] for each in client.get("/settings/default-models").json() if each["type"] == "video"]
    assert (video["id"], video["unavailable"], video["unavailable_kind"]) == ("old-video", NOT_LISTED, "no_client")


def test_a_model_its_client_dropped_cant_be_chosen(client, store, project_id, dropped_default):
    # It isn't retired until the next sync, even once another is the default.
    store.set_default_model("mock", "mock-video")

    refused = [
        client.put("/settings/default-models/video", json=DROPPED),
        client.put(f"/projects/{project_id}/models/video", json=DROPPED),
        client.post("/projects", json={"title": "On a dropped model", "premise": "Later",
                                       "models": {"video": DROPPED}}),
    ]

    assert [(each.status_code, each.json()["detail"]) for each in refused] == [(400, NOT_LISTED)] * 3
    assert defaults(client)["video"] == "mock/mock-video"
    assert store.load_project(project_id).model_choices["video"].platform == KIT_PLATFORM
    assert not store.project_exists("on-a-dropped-model")


def test_a_project_on_a_model_its_client_dropped_still_runs_it(client, pipeline, store, worker, project_id,
                                                               dropped_default):
    project = store.load_project(project_id)
    project.model_choices["video"] = ModelChoice(**DROPPED)
    store.save_project(project)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    for step in ("voice", "keyframe"):
        pipeline.run(project_id, scene, step)

    queued = client.post(f"/projects/{project_id}/scenes/{scene}/jobs", json={"step": "video", "shot": "shot_01"})
    job = worker.run_once()

    assert (queued.status_code, job.status, job.error) == (202, "succeeded", None)
    [take] = pipeline.slot(project_id, scene, "video", shot="shot_01").takes
    assert take.model == "mock/old-video"


def test_what_goes_by_a_projects_own_model_still_uses_one_its_client_dropped(client, store):
    # As the edit form asks for them: a suggestion with the project's text model, and a voice of its speech model.
    store.add_model(Model("mock", "old-text", ModelType.TEXT))
    store.add_model(Model("mock", "old-speech", ModelType.SPEECH))
    for model_id in ("old-text", "old-speech"):
        store.set_default_model("mock", model_id)
    models = {"text": {"platform": "mock", "model_id": "old-text"},
              "speech": {"platform": "mock", "model_id": "old-speech"}}

    suggested = client.post("/suggestions", json={"field": "voice", "draft": DRAFT, "models": models})
    sample = client.post("/models/mock/old-speech/voices/deep/sample")

    assert (suggested.status_code, sample.status_code) == (200, 200)
    [speech] = [model for model in client.get("/models/unavailable").json() if model["id"] == "old-speech"]
    assert (speech["default_voice"], speech["has_voices"]) == ("default", True)


def test_a_speech_model_whose_client_is_gone_has_no_voices_to_choose_from(client, store):
    # Nothing can list them, so the edit form mustn't ask for one.
    store.add_platform(Platform("closed"))
    store.add_model(Model("closed", "closed-speech", ModelType.SPEECH))
    store.set_default_model("closed", "closed-speech")

    [speech] = [model for model in client.get("/models/unavailable").json() if model["platform"] == "closed"]
    assert (speech["has_voices"], speech["unavailable_kind"]) == (False, "no_client")


def test_a_dropped_model_is_refused_as_dropped_before_its_key_is_asked_for(client, store):
    store.add_model(Model("kling", "old-kling", ModelType.VIDEO))

    refused = client.put("/settings/default-models/video", json={"platform": "kling", "model_id": "old-kling"})

    assert (refused.status_code, refused.json()["detail"]) == (400, "No client runs kling/old-kling any more")


def test_a_type_left_out_takes_its_default_even_one_that_cant_run(client, store, dropped_default):
    # Lip sync's default needs a key that isn't set; the video's isn't listed by its client.
    store.set_default_model("sync", "sync-3")

    created = client.post("/projects", json={"title": "Left out", "premise": "Later"})

    assert created.status_code == 201
    choices = store.load_project(created.json()["id"]).model_choices
    assert (choices["video"].model_id, choices["lipsync"].model_id) == ("old-video", "sync-3")


def test_a_dropped_default_is_retired_once_another_is_chosen(client, db_sessions, store):
    dropped = Model("mock", "old-video", ModelType.VIDEO)
    sync_catalog(db_sessions, [*BaseClient.declared_models(), dropped])
    store.set_default_model("mock", "old-video")

    sync_catalog(db_sessions)

    assert NOT_LISTED in [model["unavailable"] for model in client.get("/models/unavailable").json()]

    assert client.put("/settings/default-models/video", json={"platform": "mock",
                                                              "model_id": "mock-video"}).status_code == 200
    sync_catalog(db_sessions)

    assert store.load_catalog().model("mock", "old-video").retired
    assert "old-video" not in {model["id"] for model in client.get("/models/unavailable").json()}


# API keys


def test_every_platform_that_takes_a_key_is_listed(client):
    listed = client.get("/settings/keys").json()

    assert [each["platform"] for each in listed] == [
        "anthropic", "byteplus", "elevenlabs", "google", "kling", "openai", "openrouter", "sync",
    ]
    kling = next(each for each in listed if each["platform"] == "kling")
    assert kling == {
        "platform": "kling", "provider": "Kling", "note": "", "is_set": False, "readable": False, "hint": None,
        "updated_at": None, "updated_by": None, "can_test": True,
    }


def test_a_key_is_set_and_never_shown(client):
    saved = client.put("/settings/keys/kling", json={"key": "kling-secret-1a2b"})

    assert saved.status_code == 200
    assert (saved.json()["is_set"], saved.json()["readable"], saved.json()["hint"]) == (True, True, "1a2b")
    assert saved.json()["updated_by"] == "tester"
    listed = client.get("/settings/keys")
    assert "kling-secret" not in saved.text + listed.text
    assert client.delete("/settings/keys/kling").status_code == 204
    assert next(each for each in client.get("/settings/keys").json() if each["platform"] == "kling")["is_set"] is False


def test_what_a_key_cant_be_or_where(client):
    assert client.put("/settings/keys/mock", json={"key": "a-key"}).status_code == 404
    assert client.put("/settings/keys/kling", json={"key": "two words"}).json()["detail"] == (
        "The key has a space or a line break in it; paste the key alone"
    )
    assert client.put("/settings/keys/kling", json={"key": ""}).status_code == 422
    assert client.delete("/settings/keys/mock").status_code == 404


def test_a_model_whose_key_isnt_set_cant_be_chosen(client, project_id):
    def kling():
        return next(model for model in client.get("/models?type=video").json() if model["platform"] == "kling")

    assert kling()["unavailable"] == "Kling's API key isn't set. Add it in Settings to use its models."
    assert kling()["unavailable_kind"] == "api_key"
    refused = client.put(f"/projects/{project_id}/models/video", json={"platform": "kling", "model_id": "kling-4.0"})
    assert (refused.status_code, refused.json()["detail"]) == (
        400, "kling/kling-4.0 can't run: Kling's API key isn't set. Add it in Settings to use its models.",
    )
    assert client.put("/settings/default-models/video", json={"platform": "kling",
                                                              "model_id": "kling-4.0"}).status_code == 400

    client.put("/settings/keys/kling", json={"key": "kling-secret-1a2b"})

    assert kling()["unavailable"] is None
    assert client.put(f"/projects/{project_id}/models/video", json={"platform": "kling",
                                                                    "model_id": "kling-4.0"}).status_code == 204


def test_a_local_model_without_its_libraries_cant_be_chosen(client, project_id, missing_libraries):
    # As on a release's ready-made images, which leave out the "local" extra.
    missing_libraries.update({"torch", "kokoro"})

    local = {model["id"]: model for model in client.get("/models").json() if model["platform"] == "local"}
    not_installed = {model_id for model_id, model in local.items() if model["unavailable_kind"] == "not_installed"}
    assert not_installed == {
        "qwen-image-2.1-turbo", "ltx-2.5-distilled", "acestep-v1.5-xl-turbo", "stable-audio-3-medium", "kokoro-82m",
    }
    assert {local[model_id]["unavailable"] for model_id in not_installed} == {LocalClient.WITHOUT_LIBRARIES}
    # The text model runs on Ollama, which needs nothing from the extra.
    assert (local["qwen3.5-9b"]["unavailable"], local["qwen3.5-9b"]["unavailable_kind"]) == (None, None)

    image = {"platform": "local", "model_id": "qwen-image-2.1-turbo"}
    refused = client.put(f"/projects/{project_id}/models/reference_image", json=image)
    assert (refused.status_code, refused.json()["detail"]) == (
        400, f"local/qwen-image-2.1-turbo can't run: {LocalClient.WITHOUT_LIBRARIES}",
    )
    assert client.put("/settings/default-models/image", json=image).status_code == 400
    voices = client.get("/models/local/kokoro-82m/voices")
    assert (voices.status_code, voices.json()["detail"]) == (400, LocalClient.WITHOUT_LIBRARIES)

    missing_libraries.clear()

    image_model = next(model for model in client.get("/models?type=image").json()
                       if model["id"] == "qwen-image-2.1-turbo")
    assert image_model["unavailable"] is None
    assert client.put(f"/projects/{project_id}/models/reference_image", json=image).status_code == 204


LOCAL_TEXT = {"platform": "local", "model_id": "qwen3.5-9b"}


def test_the_local_text_model_without_ollama_cant_be_chosen(client, project_id, ollama):
    def listed():
        model = next(model for model in client.get("/models?type=text").json() if model["id"] == "qwen3.5-9b")
        return model["unavailable"], model["unavailable_kind"]

    def choose(path):
        response = client.put(path, json=LOCAL_TEXT)
        return response.status_code, response.json()["detail"] if response.status_code == 400 else None

    script, default = f"/projects/{project_id}/models/script", "/settings/default-models/text"
    has_it, ollama.pulled = ollama.pulled, None

    assert listed() == (WITHOUT_OLLAMA, "not_installed")
    assert choose(script) == choose(default) == (400, f"local/qwen3.5-9b can't run: {WITHOUT_OLLAMA}")

    ollama.pulled = frozenset()

    reason, kind = listed()
    assert kind == "not_installed" and "ollama pull qwen3.5:9b" in reason
    assert choose(script) == (400, f"local/qwen3.5-9b can't run: {reason}")

    ollama.pulled = has_it

    assert listed() == (None, None)
    assert choose(script) == (204, None)
    assert choose(default) == (200, None)


def test_the_local_text_model_whose_ollama_address_isnt_asked_cant_be_chosen(client, project_id, monkeypatch):
    # An address with a password, which is neither asked nor shown.
    settings = ollama_text.get_settings().model_copy(update={"mythra_ollama_url": "http://me:zq7hunter@gpu-box:11434"})
    monkeypatch.setattr(ollama_text, "get_settings", lambda: settings)
    monkeypatch.setattr(ollama_text, "pulled", lambda: pytest.fail("Ollama was asked which models it has"))

    model = next(model for model in client.get("/models?type=text").json() if model["id"] == "qwen3.5-9b")
    reason = model["unavailable"]
    assert model["unavailable_kind"] == "not_installed" and "MYTHRA_OLLAMA_URL isn't one Mythra can ask" in reason
    assert "zq7hunter" not in reason and "gpu-box" not in reason
    response = client.put(f"/projects/{project_id}/models/script", json=LOCAL_TEXT)
    assert (response.status_code, response.json()["detail"]) == (400, f"local/qwen3.5-9b can't run: {reason}")


def test_a_project_keeps_the_local_text_model_while_ollama_is_away(client, pipeline, project_id, ollama):
    assert client.put(f"/projects/{project_id}/models/script", json=LOCAL_TEXT).status_code == 204
    assert client.put("/settings/default-models/text", json=LOCAL_TEXT).status_code == 200
    scene = client.post(f"/projects/{project_id}/scenes", json={}).json()["number"]
    costs = [f"/projects/{project_id}/costs", f"/projects/{project_id}/scenes/{scene}/costs"]
    before = [client.get(path).json() for path in costs]

    ollama.pulled = None

    assert client.patch(f"/projects/{project_id}", json={"title": "Renamed"}).status_code == 200
    project = pipeline.load_project(project_id)
    assert (project.title, project.model_choices["script"].model_id) == ("Renamed", "qwen3.5-9b")
    # What it's expected to cost doesn't go by whether Ollama is there.
    assert [client.get(path).json() for path in costs] == before
    text = next(each for each in client.get("/settings/default-models").json() if each["type"] == "text")
    assert (text["model"]["id"], text["model"]["unavailable"]) == ("qwen3.5-9b", WITHOUT_OLLAMA)


def test_a_key_is_tested_with_its_provider(client, monkeypatch, caplog):
    asked = []

    def check(cls, key):
        asked.append(key)
        if key == "typo":
            raise ProviderError("setup", "HTTP 401: invalid key", provider="Kling")

    monkeypatch.setattr(KlingClient, "check_key", classmethod(check))
    client.put("/settings/keys/kling", json={"key": "kling-secret-1a2b"})

    assert client.post("/settings/keys/kling/test", json={}).json() == {
        "works": True, "message": "Kling took the key.",
    }
    assert client.post("/settings/keys/kling/test", json={"key": "typo"}).json() == {
        "works": False, "message": "Kling refused the key. Check that it was copied whole and is still active.",
    }
    assert asked == ["kling-secret-1a2b", "typo"]
    assert "kling-secret" not in caplog.text
    assert client.post("/settings/keys/sync/test", json={}).json()["detail"] == "No key is set for sync.so"


# Prices and limits


def test_the_prices_say_where_each_comes_from(client):
    client.put("/settings/prices/models/kling/kling-4.0", json={"billing": "per_use", "rates": {"seconds": 0.12}})

    prices = client.get("/settings/prices").json()

    assert prices["currency"] == "USD" and prices["unused"] == []
    kling = next(each for each in prices["platforms"] if each["platform"] == "kling")
    assert (kling["provider"], kling["editable"], kling["plan"]["billing"]) == ("Kling", True, "per_use")
    assert kling["models"][0]["meters"] == [
        {"meter": "seconds", "label": "seconds", "per": 1, "file": 0.157, "own": 0.12, "rate": 0.12},
    ]
    assert kling["models"][0]["updated_by"] == "tester"


def test_a_platforms_plan_and_a_models_rates_are_set_and_reset(client, pipeline):
    plan = {"billing": "allowance", "plan_price": 32, "allowance": 5000000}
    assert client.put("/settings/prices/platforms/byteplus", json=plan).status_code == 204
    rates = {"billing": "allowance", "rates": {"tokens": 1}}
    assert client.put("/settings/prices/models/byteplus/dreamina-seedance-2-5-260628", json=rates).status_code == 204

    platforms = client.get("/settings/prices").json()["platforms"]
    byteplus = next(each for each in platforms if each["platform"] == "byteplus")
    assert byteplus["own"] == {"billing": "allowance", "plan_price": 32.0, "allowance": 5000000.0}
    seedance = next(each for each in byteplus["models"] if each["model_id"] == "dreamina-seedance-2-5-260628")
    assert seedance["meters"][0]["rate"] == 1

    assert client.delete("/settings/prices/platforms/byteplus").status_code == 204
    assert client.delete("/settings/prices/models/byteplus/dreamina-seedance-2-5-260628").status_code == 204
    assert pipeline.settings.own() == []


def test_a_model_whose_id_has_a_slash_has_its_rates_and_limit_set_and_reset(client, pipeline):
    # As the client sends it: the slash is encoded.
    model = "openrouter/alibaba%2Fhappywan"
    rates = {"billing": "per_use", "rates": {"seconds": 0.12}}
    assert client.put(f"/settings/prices/models/{model}", json=rates).status_code == 204
    assert client.put(f"/settings/limits/models/{model}", json={"at_once": 3}).status_code == 204

    platforms = client.get("/settings/prices").json()["platforms"]
    [happywan] = next(each for each in platforms if each["platform"] == "openrouter")["models"]
    assert (happywan["model_id"], happywan["meters"][0]["rate"]) == ("alibaba/happywan", 0.12)
    limits = {each["name"]: each["limit"] for each in client.get("/settings/limits").json()["models"]}
    assert limits["openrouter/alibaba/happywan"]["at_once"] == 3

    assert client.delete(f"/settings/prices/models/{model}").status_code == 204
    assert client.delete(f"/settings/limits/models/{model}").status_code == 204
    assert pipeline.settings.own() == []


def test_prices_that_cant_be_set(client):
    def refused(path, body):
        response = client.put(path, json=body)
        return response.status_code, response.json()["detail"]

    assert refused("/settings/prices/platforms/local", {"billing": "per_use"}) == (
        400, "Local's models cost nothing, so its billing can't be changed",
    )
    assert refused("/settings/prices/platforms/kling", {"billing": "allowance"})[1] == (
        "an allowance needs plan_prices or plan_price"
    )
    assert refused("/settings/prices/models/sync/sync-3", {"billing": "per_use", "rates": {"seconds": 1}})[0] == 400
    assert refused("/settings/prices/models/sync/nope", {"billing": "per_use", "rates": {}})[0] == 404
    assert client.put("/settings/prices/platforms/kling", json={"billing": "free"}).status_code == 422


def test_limits_are_set_and_reset(client, pipeline):
    assert client.put("/settings/limits/groups/sync", json={"at_once": 3}).status_code == 204
    own = {"at_once": 2, "per_minute": 10}
    assert client.put("/settings/limits/models/kling/kling-4.0", json=own).status_code == 204

    limits = client.get("/settings/limits").json()

    sync = next(each for each in limits["groups"] if each["name"] == "sync")
    assert (sync["file"]["at_once"], sync["own"], sync["limit"]["at_once"]) == (1, {"at_once": 3}, 3)
    kling = next(each for each in limits["models"] if each["name"] == "kling/kling-4.0")
    assert (kling["file"], kling["limit"]) == (None, {"at_once": 2, "per_minute": 10, "per_day": None})
    refused = client.put("/settings/limits/models/sync/sync-3", json={"at_once": 2})
    assert refused.status_code == 400 and "shares the sync group's limit" in refused.json()["detail"]
    assert client.put("/settings/limits/groups/cloud", json={"at_once": 2}).status_code == 404
    assert client.put("/settings/limits/groups/sync", json={"at_once": 0}).status_code == 422

    assert client.delete("/settings/limits/groups/sync").status_code == 204
    assert client.delete("/settings/limits/models/kling/kling-4.0").status_code == 204
    assert pipeline.settings.own() == []


# Plans


def test_plans_are_listed_and_checked_again(client, pipeline, monkeypatch):
    asked = []

    def subscription_of(model):
        asked.append(model.platform)
        return Subscription("creator", 100_000, used=1_000) if model.platform == "elevenlabs" else None

    monkeypatch.setattr(pipeline.settings, "plans", Plans(subscription_of))
    client.put("/settings/prices/platforms/byteplus", json={
        "billing": "allowance", "plan_price": 32, "allowance": 5000000, "ends_on": "2099-03-07",
    })

    plans = {each["platform"]: each for each in client.get("/settings/plans").json()}

    assert plans["byteplus"]["ends_on"] == "2099-03-07"
    assert plans["elevenlabs"]["reported"]["left"] == 99_000
    assert "sync" not in plans
    checked = client.post("/settings/plans/elevenlabs/check")
    assert checked.status_code == 200 and checked.json()["reported"]["name"] == "creator"
    assert asked.count("elevenlabs") == 2
    assert client.post("/settings/plans/nowhere/check").status_code == 404
