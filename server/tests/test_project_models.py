"""What a project says of its steps' models (GET /projects/{id}/models): the model each step would call, and why it
can't run here, if it can't."""

import pytest
from conftest import KIT_PLATFORM, kit_project
from cryptography.fernet import Fernet
from sqlalchemy import update
from test_demo import as_guest, create, demo_app

from server.clients.base_client import BaseClient
from server.clients.local_client import (
    local_image_client,
    local_music_client,
    local_text_client,
    local_video_client,
    ollama_text,
)
from server.clients.local_client.local_client import LocalClient
from server.clients.local_client.local_text_client import WITHOUT_OLLAMA
from server.constants.ai_platforms import Model, ModelType
from server.db.tables import ModelRow
from server.deployment.demo import NOT_IN_DEMO
from server.deployment.keys import ApiKeyStore
from server.production.models import ModelChoice

RUNS = (None, None)
KLING_KEY = "Kling's API key isn't set. Add it in Settings to use its models."
SYNC_KEY = "sync.so's API key isn't set. Add it in Settings to use its models."
# The steps of a film that use a model, as its workflow's default options have them, with the kit's model of each.
KIT_STEPS = {
    "script": "kit/kit-text", "reference_image": "kit/kit-image", "voice": "kit/kit-speech",
    "keyframe": "kit/kit-image", "end_frame": "kit/kit-image", "video": "kit/kit-video", "lipsync": "kit/kit-lipsync",
    "sound_effect": "kit/kit-sound", "ambience": "kit/kit-sound", "music": "kit/kit-music",
}


def step_models(client, project_id, **request) -> dict[str, tuple[str, str | None, str | None]]:
    """What the project says of each step, in the order it says them: its model, and why it can't run, with the
    kind."""
    response = client.get(f"/projects/{project_id}/models", **request)
    assert response.status_code == 200, response.json()
    return {
        each["step"]: (f"{each['platform']}/{each['model_id']}", each["unavailable"], each["unavailable_kind"])
        for each in response.json()
    }


def cant_run(client, project_id, **request) -> dict[str, tuple[str, str | None, str | None]]:
    """The steps whose model can't run."""
    return {step: said for step, said in step_models(client, project_id, **request).items() if said[1:] != RUNS}


def save_model(store, project_id, step, platform, model_id) -> None:
    """Save a step's model as a project chose it when it could, whatever has happened to the model since."""
    project = store.load_project(project_id)
    project.model_choices[step] = ModelChoice(platform=platform, model_id=model_id)
    store.save_project(project)


def test_every_step_that_uses_a_model_says_which(client, project_id, kit):
    listed = client.get(f"/projects/{project_id}/models")

    assert listed.status_code == 200
    assert listed.json()[0] == {
        "step": "script", "platform": "kit", "model_id": "kit-text", "unavailable": None, "unavailable_kind": None,
    }
    said = step_models(client, project_id)
    assert list(said) == list(KIT_STEPS)
    assert said == {step: (model, None, None) for step, model in KIT_STEPS.items()}
    # Nothing is run to find out.
    assert kit.calls == []
    assert client.get("/projects/nope/models").status_code == 404


def test_the_workflow_decides_which_steps_are_said(client, store, project_id):
    save_model(store, project_id, "lipsync", "sync", "sync-3")

    def with_options(**choices):
        changed = client.put(f"/projects/{project_id}/workflow", json={"workflow": "film", "choices": choices})
        assert changed.status_code == 200, changed.json()
        return step_models(client, project_id)

    # A step the workflow leaves out isn't run, so its model isn't said.
    spoken_in_the_video = with_options(lines="video")
    assert list(spoken_in_the_video) == [step for step in KIT_STEPS if step not in ("voice", "lipsync")]
    assert cant_run(client, project_id) == {}

    assert with_options()["lipsync"] == ("sync/sync-3", SYNC_KEY, "api_key")
    assert cant_run(client, project_id) == {"lipsync": ("sync/sync-3", SYNC_KEY, "api_key")}

    staged = with_options(staging="three_d")
    assert list(staged) == [
        "script", "reference_image", "voice", "set", "staging", "plate", "keyframe", "end_frame", "video", "lipsync",
        "sound_effect", "ambience", "music",
    ]
    assert (staged["set"], staged["staging"], staged["plate"]) == (
        ("kit/kit-text", None, None), ("kit/kit-text", None, None), ("kit/kit-image", None, None),
    )


def test_a_model_whose_key_was_removed_says_so(client, db_sessions, project_id):
    client.put("/settings/keys/kling", json={"key": "kling-secret-1a2b"})
    kling = {"platform": "kling", "model_id": "kling-4.0"}
    assert client.put(f"/projects/{project_id}/models/video", json=kling).status_code == 204
    assert step_models(client, project_id)["video"] == ("kling/kling-4.0", None, None)
    assert cant_run(client, project_id) == {}

    assert client.delete("/settings/keys/kling").status_code == 204

    assert cant_run(client, project_id) == {"video": ("kling/kling-4.0", KLING_KEY, "api_key")}

    # As is one saved with another secret key file than the deployment has now.
    ApiKeyStore(db_sessions, Fernet(Fernet.generate_key())).set("kling", "old-secret-key")
    assert cant_run(client, project_id) == {"video": (
        "kling/kling-4.0",
        "Kling's API key can't be read: Mythra's secret key file changed since it was saved. Enter it again in "
        "Settings.",
        "api_key",
    )}


def test_a_local_model_that_isnt_installed_any_more_says_so(client, project_id, missing_libraries, ollama):
    image = {"platform": "local", "model_id": "qwen-image-2.1-turbo"}
    text = {"platform": "local", "model_id": "qwen3.5-9b"}
    assert client.put(f"/projects/{project_id}/models/keyframe", json=image).status_code == 204
    assert client.put(f"/projects/{project_id}/models/script", json=text).status_code == 204
    assert cant_run(client, project_id) == {}

    # As after moving to a release's ready-made images, which leave out the "local" extra.
    missing_libraries.update({"torch"})

    assert cant_run(client, project_id) == {
        "keyframe": ("local/qwen-image-2.1-turbo", LocalClient.WITHOUT_LIBRARIES, "not_installed"),
    }

    missing_libraries.clear()
    has_it, ollama.pulled = ollama.pulled, None

    assert cant_run(client, project_id) == {"script": ("local/qwen3.5-9b", WITHOUT_OLLAMA, "not_installed")}

    ollama.pulled = frozenset()

    [(step, (model, reason, kind))] = cant_run(client, project_id).items()
    assert (step, model, kind) == ("script", "local/qwen3.5-9b", "not_installed")
    assert reason is not None and "ollama pull qwen3.5:9b" in reason

    ollama.pulled = has_it

    assert cant_run(client, project_id) == {}


def test_a_model_that_isnt_offered_any_more_but_still_runs_says_nothing(client, pipeline, store, project_id):
    # One its client, which still runs others of the type, doesn't list any more; and a retired one.
    store.add_model(Model("mock", "old-video", ModelType.VIDEO, supports_first_frame=True, clip_seconds=(4, 6, 8),
                          aspect_ratios=("16:9",)))
    store.add_model(Model(KIT_PLATFORM, "kit-text-old", ModelType.TEXT, retired=True))
    save_model(store, project_id, "video", "mock", "old-video")
    save_model(store, project_id, "script", KIT_PLATFORM, "kit-text-old")

    said = step_models(client, project_id)

    assert (said["video"], said["script"]) == (("mock/old-video", None, None), ("kit/kit-text-old", None, None))
    assert cant_run(client, project_id) == {}
    # Neither can be chosen, which is another matter, and is said where models are listed and chosen.
    unoffered = {model["id"]: model["unavailable_kind"] for model in client.get("/models/unavailable").json()}
    assert unoffered["old-video"] == "no_client"
    refused = client.put(f"/projects/{project_id}/models/script", json={"platform": KIT_PLATFORM,
                                                                        "model_id": "kit-text-old"})
    assert (refused.status_code, refused.json()["detail"]) == (400, "kit/kit-text-old is retired")
    # The retired one does run, as the one its client dropped does (test_settings_api.py).
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    [take] = pipeline.slot(project_id, scene, "script").takes
    assert take.model == "kit/kit-text-old"


def test_a_model_that_isnt_offered_any_more_says_what_else_keeps_it_from_running(client, store, project_id):
    # Kling's client doesn't list it, and it's retired; what a step of this project would fail for is the key.
    store.add_model(Model("kling", "old-kling", ModelType.VIDEO, retired=True))
    save_model(store, project_id, "video", "kling", "old-kling")

    assert cant_run(client, project_id) == {"video": ("kling/old-kling", KLING_KEY, "api_key")}

    client.put("/settings/keys/kling", json={"key": "kling-secret-1a2b"})

    assert cant_run(client, project_id) == {}


def test_a_model_whose_platform_has_no_client_any_more_says_so(client, store, project_id):
    store.add_model(Model("no-client", "some-video", ModelType.VIDEO))
    save_model(store, project_id, "video", "no-client", "some-video")

    assert cant_run(client, project_id) == {
        "video": ("no-client/some-video", "No client runs no-client/some-video any more", "no_client"),
    }


@pytest.mark.parametrize(
    ("step", "model_type", "entries"),
    [
        ("keyframe", ModelType.IMAGE, local_image_client.REPOS),
        ("video", ModelType.VIDEO, local_video_client.REPOS),
        ("music", ModelType.MUSIC, local_music_client.REPOS),
        ("script", ModelType.TEXT, local_text_client.TAGS),
    ],
)
def test_a_local_model_its_client_cant_run_any_more_says_so(client, store, project_id, monkeypatch, step, model_type,
                                                            entries):
    # Retired, and its repository or Ollama tag taken out of its client with it: a step would fail looking it up.
    store.add_model(Model("local", "old-local", model_type, retired=True))
    save_model(store, project_id, step, "local", "old-local")

    assert cant_run(client, project_id) == {
        step: ("local/old-local", "No client runs local/old-local any more", "no_client"),
    }

    # While the client keeps what the model needs, a step still runs it, so nothing is said, as of any retired model.
    monkeypatch.setitem(entries, "old-local", next(iter(entries.values())))

    assert cant_run(client, project_id) == {}


def test_every_model_a_client_lists_is_one_it_can_run():
    # A model that's listed is offered, so its own client has to be able to run it: a table without it is a slip.
    cant = [
        str(model) for client in BaseClient._registry.values() for model in client.MODELS
        if not client.still_runs(model.id)
    ]
    assert cant == []


def test_a_step_without_a_model_of_its_own_says_its_types_default(client, store, db_sessions, project_id):
    project = store.load_project(project_id)
    del project.model_choices["lipsync"]
    store.save_project(project)
    store.set_default_model("sync", "sync-3")

    assert cant_run(client, project_id) == {"lipsync": ("sync/sync-3", SYNC_KEY, "api_key")}

    # A type without a default has no model to say; the other steps are said all the same.
    with db_sessions.begin() as session:
        session.execute(update(ModelRow).where(ModelRow.type == ModelType.LIPSYNC.value).values(is_default=False))

    assert list(step_models(client, project_id)) == [step for step in KIT_STEPS if step != "lipsync"]


def test_a_demo_says_which_of_a_projects_models_it_doesnt_run(pipeline, queue, users, store, kit_catalog,
                                                              monkeypatch):
    # Made before this was a demo, on the kit's models and the local text model.
    before = kit_project(pipeline, "Made Before")
    save_model(store, before, "script", "local", "qwen3.5-9b")
    # One whose provider's key isn't set, and one that no client runs: the demo's reason comes before a key's, and
    # that nothing can run it before the demo's.
    save_model(store, before, "lipsync", "sync", "sync-3")
    store.add_model(Model("no-client", "some-video", ModelType.VIDEO))
    save_model(store, before, "video", "no-client", "some-video")
    users.create_user("admin", "admin-password")
    monkeypatch.setattr(ollama_text, "pulled", lambda: pytest.fail("The demo asked Ollama which models it has"))
    with demo_app(pipeline, queue, users) as client:
        first, second = as_guest(client), as_guest(client)
        own = create(client, first)

        # A guest's project takes the defaults, which a demo has the mock's models for.
        said = step_models(client, own, headers=first)
        assert list(said) == list(KIT_STEPS)
        assert {model.split("/")[0] for model, _, _ in said.values()} == {"mock"}
        assert cant_run(client, own, headers=first) == {}
        # Another's project is as one that isn't there, and so is one made before the demo.
        assert client.get(f"/projects/{own}/models", headers=second).status_code == 404
        assert client.get(f"/projects/{before}/models", headers=first).status_code == 404

        admin = {"Authorization": f"Bearer {users.login('admin', 'admin-password').token}"}
        said = step_models(client, before, headers=admin)
    assert said["script"] == ("local/qwen3.5-9b", NOT_IN_DEMO, "not_run")
    assert said == {
        **{step: (model, NOT_IN_DEMO, "not_run") for step, model in KIT_STEPS.items()},
        "script": ("local/qwen3.5-9b", NOT_IN_DEMO, "not_run"),
        "lipsync": ("sync/sync-3", NOT_IN_DEMO, "not_run"),
        "video": ("no-client/some-video", "No client runs no-client/some-video any more", "no_client"),
    }
