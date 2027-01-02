import os
import time
from datetime import timedelta

import pydantic
import pytest
from sqlalchemy import String, update

from server.db import tables
from server.production import models
from server.production import store as store_module
from server.production.media import MediaStore, content_hash
from server.production.target import Target


@pytest.fixture
def project(store):
    project = models.Project(
        id="test-project",
        title="Test Project",
        premise="A premise",
        narrator_voices={"kit": "narrator"},
        characters=[
            models.Character(id="zed", name="Zed", description="Listed first", voices={"kit": "zed-voice"}),
            models.Character(id="amy", name="Amy", description="Listed second"),
        ],
        locations=[models.Location(id="town", name="Town", description="A town")],
        model_choices={"script": models.ModelChoice(platform="mock", model_id="mock-text")},
    )
    store.save_project(project)
    return project


SHOT_1 = Target.for_shot(1, "shot_01")


def media_take(store, slot, data=b"data", step="voice", target=SHOT_1):
    return store.add_take("test-project", step, target, slot, data=data, extension=".mp3", input_hash="h")


# Projects


def test_project_round_trip_keeps_order_and_bumps_the_version(store, project):
    loaded = store.load_project(project.id)

    assert loaded == project
    assert [c.id for c in loaded.characters] == ["zed", "amy"]
    assert loaded.version == 1
    assert store.project_exists(project.id)
    assert store.project_ids() == [project.id]


def test_removed_characters_are_removed(store, project):
    project.characters = project.characters[1:]
    store.save_project(project)
    assert [c.id for c in store.load_project(project.id).characters] == ["amy"]


def test_missing_project_fails(store):
    with pytest.raises(store_module.ProjectNotFoundError):
        store.load_project("missing")
    assert not store.project_exists("missing")


def test_a_projects_title_is_read_by_its_id(store, project):
    assert store.project_title(project.id) == "Test Project"
    assert store.project_title("missing") is None


def test_saving_an_outdated_project_fails(store, project):
    first = store.load_project(project.id)
    second = store.load_project(project.id)
    first.title = "First edit"
    store.save_project(first)

    second.title = "Second edit"
    with pytest.raises(store_module.ConcurrentEditError):
        store.save_project(second)
    assert store.load_project(project.id).title == "First edit"


def test_creating_an_existing_project_fails(store, project):
    with pytest.raises(store_module.ConcurrentEditError):
        store.save_project(models.Project(id=project.id, title="Again", premise="Again"))


def test_a_project_saved_with_the_longest_aspect_ratio_still_loads(store, project):
    # Before a ratio had a length, any two whole numbers that fit the column were saved.
    for ratio in ("12345678:1234567", "1:" + "9" * 14, "9" * 14 + ":1"):
        saved = update(tables.ProjectRow).where(tables.ProjectRow.id == project.id).values(aspect_ratio=ratio)
        with store.sessions.begin() as session:
            session.execute(saved)
        assert store.load_project(project.id).aspect_ratio == ratio
    with pytest.raises(pydantic.ValidationError, match="at most 16 characters"):
        models.Project(id="wide", title="Wide", premise="A premise", aspect_ratio="12345678:12345678")


def test_the_database_holds_the_longest_id_and_aspect_ratio():
    # What these types refuse past their length would otherwise fail where it's saved.
    assert tables.Id.length == models.MAX_ID_CHARS
    ratio = tables.ProjectRow.aspect_ratio.type
    assert isinstance(ratio, String) and ratio.length == models.MAX_ASPECT_RATIO_CHARS
    assert tables.JobRow.shot.type is tables.Id and tables.JobRow.effect.type is tables.Id


# Scenes


def test_scene_round_trip_and_scenes_come_in_the_order_they_were_added(store, project):
    for number in (2, 10, 1):
        store.save_scene(project.id, models.SceneState(number=number, direction=f"direction {number}"))

    assert store.scene_numbers(project.id) == [2, 10, 1]
    loaded = store.load_scene(project.id, 10)
    assert (loaded.direction, loaded.version) == ("direction 10", 1)


def test_missing_scene_fails(store, project):
    with pytest.raises(store_module.SceneNotFoundError):
        store.load_scene(project.id, 1)


def test_saving_an_outdated_scene_fails(store, project):
    store.save_scene(project.id, models.SceneState(number=1))
    first = store.load_scene(project.id, 1)
    second = store.load_scene(project.id, 1)
    store.save_scene(project.id, first)

    with pytest.raises(store_module.ConcurrentEditError):
        store.save_scene(project.id, second)


# Takes


def test_media_takes_are_written_numbered_selected_and_saved(store, project):
    scene = models.SceneState(number=1)
    slot = scene.slots.setdefault("voice/shot_01", models.Slot(error="old failure", skipped_hash="old skip"))

    first = media_take(store, slot, b"one")
    second = media_take(store, slot, b"two")
    store.save_scene(project.id, scene)

    assert (first.number, second.number, slot.selected) == (1, 2, 2)
    assert first.media_key == "test-project/scenes/001/shots/shot_01/voice/take_01.mp3"
    assert first.content_hash == content_hash(b"one")
    assert store.read_media(second) == b"two"
    assert slot.error is None and slot.skipped_hash is None

    loaded = store.load_scene(project.id, 1).slots["voice/shot_01"]
    assert [take.number for take in loaded.takes] == [1, 2]
    assert loaded.selected == 2
    assert loaded.takes[0].created_at is not None


def test_effect_slots_round_trip_with_their_own_media_folder(store, project):
    scene = models.SceneState(number=1, next_effect_number=3)
    slot = scene.slots.setdefault("sound_effect/shot_01/sfx_02", models.Slot())
    take = store.add_take(project.id, "sound_effect", Target.for_effect(1, "shot_01", "sfx_02"), slot, data=b"boom",
                          extension=".mp3", input_hash="h")
    store.save_scene(project.id, scene)

    loaded = store.load_scene(project.id, 1)
    assert loaded.slots["sound_effect/shot_01/sfx_02"].selected_take().media_key == take.media_key
    assert take.media_key == "test-project/scenes/001/shots/shot_01/sound_effect/sfx_02/take_01.mp3"
    assert loaded.next_effect_number == 3


def test_content_takes_are_stored_in_the_database(store, project):
    scene = models.SceneState(number=1)
    slot = scene.slots.setdefault("script", models.Slot())
    content = {"summary": "Something happens", "shots": []}

    take = store.add_take(project.id, "script", Target.for_scene(1), slot, content=content, input_hash="h")
    store.save_scene(project.id, scene)

    loaded = store.load_scene(project.id, 1).slots["script"].selected_take()
    assert (loaded.media_key, loaded.content) == (None, content)
    assert loaded.content_hash == take.content_hash


def test_a_take_needs_exactly_one_kind_of_payload(store, project):
    with pytest.raises(ValueError):
        store.add_take(project.id, "voice", Target.for_scene(1), models.Slot(), input_hash="h")
    with pytest.raises(ValueError):
        store.add_take(project.id, "voice", Target.for_scene(1), models.Slot(), data=b"x", content={}, input_hash="h")


def test_the_projects_own_outputs_are_saved_by_their_slot(store, project):
    # The whole film's: no scene and no asset, its files under the project.
    slot = models.Slot()
    store.add_take(project.id, "film", Target.for_project(), slot, data=b"film", extension=".mp4", input_hash="h")
    store.save_slot(project.id, "film", Target.for_project(), slot)

    loaded = store.load_project(project.id)
    assert loaded.project_slots["film"].selected_take().media_key == "test-project/film/take_01.mp4"
    # Saving it counts as a change to the project, so a copy loaded before it can't be saved whole.
    assert loaded.version == project.version + 1
    with pytest.raises(store_module.ConcurrentEditError):
        store.save_project(project)


def test_project_slots_are_saved_with_the_project(store, project):
    slot = project.project_slots.setdefault("reference_image/character/amy", models.Slot())
    store.add_take(project.id, "reference_image", Target.for_asset("character", "amy"), slot, data=b"img",
                   extension=".png", input_hash="h")
    store.save_project(project)

    loaded = store.load_project(project.id).project_slots["reference_image/character/amy"]
    assert loaded.selected_take().media_key == "test-project/assets/character/amy/reference_image/take_01.png"


def test_what_a_take_is_based_on_is_saved_and_changes_as_its_accepted(store, project):
    first, second = (models.Basis(takes=[models.BasisTake(output="script", take=take, content_hash="c")], seed=seed)
                     for take, seed in ((1, None), (2, 7)))
    scene, place = models.SceneState(number=1), "staging/location/town"
    slot = scene.slots.setdefault(place, models.Slot())
    for based_on in (first, None):
        store.add_take(project.id, "staging", Target.for_place(1, "town"), slot, content={}, input_hash="h",
                       based_on=based_on)
    store.save_scene(project.id, scene)
    scene = store.load_scene(project.id, 1)
    assert [take.based_on for take in scene.slots[place].takes] == [first, None]

    scene.slots[place].takes[0].based_on = second
    store.save_scene(project.id, scene)
    assert [take.based_on for take in store.load_scene(project.id, 1).slots[place].takes] == [second, None]
    # So it is by a save of the output alone.
    slot = store.load_scene(project.id, 1).slots[place]
    slot.takes[1].based_on = first
    store.save_slot(project.id, "staging", Target.for_place(1, "town"), slot)
    assert [take.based_on for take in store.load_scene(project.id, 1).slots[place].takes] == [second, first]


def test_accepting_a_take_updates_its_input_hash(store, project):
    scene = models.SceneState(number=1)
    slot = scene.slots.setdefault("voice/shot_01", models.Slot())
    media_take(store, slot)
    store.save_scene(project.id, scene)

    slot.takes[0].input_hash = "accepted"
    store.save_scene(project.id, scene)

    assert store.load_scene(project.id, 1).slots["voice/shot_01"].takes[0].input_hash == "accepted"


def test_empty_slots_are_not_saved(store, project):
    scene = models.SceneState(number=1, slots={"voice/shot_01": models.Slot()})
    store.save_scene(project.id, scene)
    assert store.load_scene(project.id, 1).slots == {}


def test_failed_save_removes_the_media_it_would_have_recorded(store, project):
    store.save_scene(project.id, models.SceneState(number=1))
    stale_copy = store.load_scene(project.id, 1)
    store.save_scene(project.id, store.load_scene(project.id, 1))

    take = media_take(store, stale_copy.slots.setdefault("voice/shot_01", models.Slot()))
    assert store.media_path(take).exists()

    with pytest.raises(store_module.ConcurrentEditError):
        store.save_scene(project.id, stale_copy)
    assert not store.media_path(take).exists()


# Orphaned media


def write_media(store, key, *, hours_old):
    store.media.write(key, b"data")
    timestamp = time.time() - hours_old * 3600
    os.utime(store.media.path(key), (timestamp, timestamp))


@pytest.fixture
def media_files(store, project):
    """A recorded take, an old orphan, a brand-new orphan (a run about to save it) and a hidden file."""
    scene = models.SceneState(number=1)
    take = media_take(store, scene.slots.setdefault("voice/shot_01", models.Slot()))
    store.save_scene(project.id, scene)
    os.utime(store.media_path(take), (time.time() - 7200, time.time() - 7200))
    write_media(store, "test-project/scenes/001/shots/shot_09/video/take_01.mp4", hours_old=2)
    write_media(store, "test-project/scenes/001/shots/shot_01/voice/take_02.mp3", hours_old=0)
    write_media(store, ".gitkeep", hours_old=2)
    return take


def test_orphaned_media_is_old_unrecorded_files_only(store, media_files):
    assert store.orphaned_media(timedelta(hours=1)) == ["test-project/scenes/001/shots/shot_09/video/take_01.mp4"]


def test_deleting_orphaned_media_removes_files_and_empty_folders(store, media_files):
    deleted = store.delete_orphaned_media(timedelta(hours=1))

    assert deleted == ["test-project/scenes/001/shots/shot_09/video/take_01.mp4"]
    assert not store.media.path("test-project/scenes/001/shots/shot_09").exists()
    assert store.media.keys() == [
        "test-project/scenes/001/shots/shot_01/voice/take_01.mp3",
        "test-project/scenes/001/shots/shot_01/voice/take_02.mp3",
    ]
    assert store.media.path(".gitkeep").exists()


def test_no_media_folder_has_no_orphans(store):
    assert store.orphaned_media() == []


# Media


def test_media_keys_cannot_leave_the_media_folder(tmp_path):
    media = MediaStore(tmp_path)
    for key in ("../outside.mp3", "/etc/passwd"):
        with pytest.raises(ValueError):
            media.path(key)


def test_slot_keys_round_trip():
    keys = (("script", 1), ("voice/shot_02", 1), ("sound_effect/shot_02/sfx_01", 1),
            ("reference_image/character/hero", None))
    for key, scene in keys:
        step_name, target = Target.from_slot_key(key, scene)
        assert target.slot_key(step_name) == key


# Models


def test_slot_take_lookup():
    take = models.Take(number=1, media_key="k", content_hash="c", input_hash="h")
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
        models.MusicCue(needed=True, descripton="typo")  # pyright: ignore[reportCallIssue]


def test_a_take_keeps_the_model_that_made_it(store, project):
    target = Target.for_asset("character", "zed")
    slot = project.project_slots.setdefault(target.slot_key("reference_image"), models.Slot())
    store.add_take(project.id, "reference_image", target, slot, data=b"made", extension=".png", input_hash="h",
                   model="kit/kit-image")
    store.add_take(project.id, "reference_image", target, slot, data=b"uploaded", extension=".png", input_hash="h",
                   source="uploaded")
    store.save_project(project)

    saved = store.load_project(project.id).project_slots[target.slot_key("reference_image")]
    assert [take.model for take in saved.takes] == ["kit/kit-image", None]
