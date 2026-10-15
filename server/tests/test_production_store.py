import pydantic
import pytest

from server.production import models, store
from server.production.target import Target


@pytest.fixture
def project_store(tmp_path):
    return store.ProjectStore(tmp_path)


@pytest.fixture
def project():
    return models.Project(
        id="test-project",
        title="Test Project",
        premise="A premise",
        characters=[models.Character(id="hero", name="Hero", description="The hero")],
    )


def test_project_round_trip(project_store, project):
    project_store.save_project(project)
    assert project_store.load_project(project.id) == project
    assert project_store.project_exists(project.id)
    assert project_store.project_ids() == [project.id]


def test_missing_project_fails(project_store):
    with pytest.raises(store.ProjectNotFoundError):
        project_store.load_project("missing")
    assert not project_store.project_exists("missing")
    assert project_store.project_ids() == []


def test_scene_round_trip_and_numbers_are_sorted(project_store, project):
    for number in (2, 10, 1):
        project_store.save_scene(project.id, models.SceneState(number=number, direction=f"direction {number}"))

    assert project_store.scene_numbers(project.id) == [1, 2, 10]
    assert project_store.load_scene(project.id, 10).direction == "direction 10"


def test_missing_scene_fails(project_store, project):
    with pytest.raises(store.SceneNotFoundError):
        project_store.load_scene(project.id, 1)


@pytest.mark.parametrize(
    "target, expected_parts",
    [
        (Target.for_scene(1), ("scenes", "001", "music")),
        (Target.for_shot(1, "shot_02"), ("scenes", "001", "shots", "shot_02", "music")),
        (Target.for_asset("character", "hero"), ("assets", "character", "hero", "music")),
    ],
    ids=["scene", "shot", "asset"],
)
def test_slot_dir_layout(project_store, project, target, expected_parts):
    path = project_store.slot_dir(project.id, "music", target)
    assert path.relative_to(project_store.project_dir(project.id)).parts == expected_parts


def test_add_take_numbers_writes_and_selects(project_store, project):
    slot = models.Slot(error="old failure", skipped_hash="old skip")
    target = Target.for_shot(1, "shot_01")

    first = project_store.add_take(project.id, "voice", target, slot, b"one", ".mp3", input_hash="h1")
    second = project_store.add_take(
        project.id, "voice", target, slot, b"two", ".mp3", input_hash="h2", source="uploaded", duration_seconds=2.0
    )

    assert (first.number, first.file) == (1, "take_01.mp3")
    assert (second.number, second.source, second.duration_seconds) == (2, "uploaded", 2.0)
    assert project_store.take_path(project.id, "voice", target, first).read_bytes() == b"one"
    assert project_store.take_path(project.id, "voice", target, second).read_bytes() == b"two"
    assert slot.selected == 2
    assert slot.selected_take() == second
    assert slot.error is None and slot.skipped_hash is None


def test_take_numbers_continue_after_the_highest(project_store, project):
    slot = models.Slot(takes=[models.Take(number=5, file="take_05.mp3", input_hash="h")])
    take = project_store.add_take(project.id, "voice", Target.for_scene(1), slot, b"x", ".mp3", input_hash="h")
    assert take.number == 6


def test_file_hash_follows_content(project_store, tmp_path):
    path = tmp_path / "file.bin"
    path.write_bytes(b"first")
    first = project_store.file_hash(path)
    assert project_store.file_hash(path) == first

    path.write_bytes(b"second version")
    assert project_store.file_hash(path) != first


def test_slot_take_lookup():
    take = models.Take(number=1, file="take_01.png", input_hash="h")
    slot = models.Slot(takes=[take], selected=1)
    assert slot.take(1) is take
    assert models.Slot().selected_take() is None
    with pytest.raises(LookupError):
        slot.take(2)


@pytest.mark.parametrize("bad_id", ["../escape", "Upper", "has space", "", "a/b"])
def test_unsafe_ids_are_rejected(bad_id):
    with pytest.raises(pydantic.ValidationError):
        models.Character(id=bad_id, name="x", description="x")


def test_unknown_fields_are_rejected():
    with pytest.raises(pydantic.ValidationError):
        models.MusicCue(needed=True, descripton="typo")
