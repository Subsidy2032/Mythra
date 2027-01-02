"""The costs routes (server/api/routes/costs.py)."""

import pytest
from conftest import kit_project, produce


@pytest.fixture
def pipeline(priced):
    """The API's pipeline prices the kit models (KIT_PRICES)."""
    return priced


@pytest.fixture
def produced(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Costly")
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return project_id, scene


def test_a_scenes_costs(client, produced):
    project_id, scene = produced

    costs = client.get(f"/projects/{project_id}/scenes/{scene}/costs").json()

    assert costs["currency"] == "USD"
    assert [each["shot"] for each in costs["shots"]] == ["shot_01", "shot_02"]
    assert costs["shots"][0] == {
        "shot": "shot_01", "spent": {"cost": 0.465, "unpriced": 0, "unrecorded": 0}, "expected": 0.465,
        "complete": True, "gaps": [], "finished": True,
    }
    video = next(each for each in costs["outputs"] if each["step"] == "video" and each["target"]["shot"] == "shot_01")
    assert video == {
        "step": "video", "target": video["target"], "spent": {"cost": 0.4, "unpriced": 0, "unrecorded": 0},
        "per_take": 0.4, "model": "kit/kit-video", "takes_per_output": 1.0, "expected": 0.4, "needs_work": False,
        "gap": None, "take_gap": None,
    }
    assert costs["takes_per_output"] == {}


def test_an_outputs_and_a_reference_images_costs(client, produced):
    project_id, scene = produced

    video = client.get(f"/projects/{project_id}/scenes/{scene}/slots/video/costs", params={"shot": "shot_02"}).json()
    hero = client.get(f"/projects/{project_id}/assets/character/hero/costs").json()

    assert video["takes"] == [{"take": 1, "cost": 0.4}]
    assert video["output"]["per_take"] == 0.4
    assert hero["takes"] == [{"take": 1, "cost": 0.04}]


def test_a_projects_costs(client, produced):
    project_id, scene = produced

    costs = client.get(f"/projects/{project_id}/costs").json()

    assert [each["number"] for each in costs["scenes"]] == [scene]
    assert costs["references"]["spent"]["cost"] == 0.08
    assert costs["other"] == {"cost": 0.0, "unpriced": 0, "unrecorded": 0}
    assert costs["total"]["spent"]["cost"] == pytest.approx(costs["scenes"][0]["spent"]["cost"] + 0.08)


def test_an_output_not_in_the_scene_is_refused(client, produced):
    project_id, scene = produced

    response = client.get(f"/projects/{project_id}/scenes/{scene}/slots/video/costs", params={"shot": "shot_09"})

    assert response.status_code == 400
