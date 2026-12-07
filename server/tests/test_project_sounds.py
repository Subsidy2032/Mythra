"""A project's own sound effects and ambience, tracks that belong to its entries, and music made as a variation."""

import json

import pytest
from conftest import script_dict, shot, wav

from server.constants.ai_platforms import Model, ModelType
from server.production.models import Owner
from server.production.pipeline import StepFailedError


def scene_with(pipeline, project_id, kit, script) -> int:
    """A scene with the script, and its voices done (3 s each, so 4 s clips)."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    number = pipeline.new_scene(project_id)
    pipeline.run(project_id, number, "script")
    pipeline.run(project_id, number, "voice")
    return number


def haunted(*, effect_track=None, ambience_track=None, music=None):
    """One shot with a line and an effect; the music cue, if given, replaces the default one."""
    effect = {"description": "A whisper", "start_seconds": 1.0, "duration_seconds": 1.0, "track": effect_track}
    script = script_dict(shots=[shot("The hall", location="town", line="Who's there?", sounds=[effect])],
                         ambience="Wind in the halls")
    script["ambience"]["track"] = ambience_track
    if music is not None:
        script["music"] = music
    return script


@pytest.fixture
def sounds(pipeline, project_id):
    """A project with a character, and a music, an effect and an ambience track."""
    pipeline.add_character(project_id, "Hollow Man", "A gaunt figure", character_id="hollow")
    pipeline.add_track(project_id, "Theme", wav(20.0), description="Slow music box waltz")
    pipeline.add_track(project_id, "Whisper", wav(1.5), description="A dry rasping whisper", kind="effect",
                       owner=Owner(kind="character", id="hollow"))
    pipeline.add_track(project_id, "Halls", wav(6.0), kind="ambience")
    return project_id


# Tracks


def test_tracks_are_saved_with_their_kind_and_owner(pipeline, sounds):
    tracks = {track.id: track for track in pipeline.load_project(sounds).tracks}

    assert {track_id: track.kind for track_id, track in tracks.items()} == {
        "theme": "music", "whisper": "effect", "halls": "ambience",
    }
    assert tracks["whisper"].owner == Owner(kind="character", id="hollow")
    assert tracks["theme"].owner is None


def test_a_track_can_only_belong_to_an_entry_in_the_bible(pipeline, sounds):
    with pytest.raises(LookupError, match="No location 'crypt'"):
        pipeline.add_track(sounds, "Drip", wav(), kind="effect", owner=Owner(kind="location", id="crypt"))
    with pytest.raises(LookupError, match="No prop 'box'"):
        pipeline.update_track(sounds, "theme", owner=Owner(kind="prop", id="box"))


def test_a_tracks_owner_changes_only_when_given(pipeline, sounds):
    pipeline.update_track(sounds, "whisper", name="Hiss")
    assert pipeline.load_project(sounds).track("whisper").owner == Owner(kind="character", id="hollow")

    pipeline.update_track(sounds, "whisper", owner=None)
    assert pipeline.load_project(sounds).track("whisper").owner is None


# Script


def test_script_prompt_lists_tracks_by_kind_with_their_owner(pipeline, sounds, kit):
    scene_with(pipeline, sounds, kit, haunted())

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "Music:\n- theme: Theme, 20s, Slow music box waltz\n" in prompt
    assert ("Sound effects:\n- whisper: Whisper, 2s, A dry rasping whisper "
            "(belongs to character hollow, Hollow Man)\n") in prompt
    assert "Ambience:\n- halls: Halls, 6s\n" in prompt


def test_script_prompt_says_when_there_are_no_tracks_of_a_kind(pipeline, project_id, kit):
    scene_with(pipeline, project_id, kit, script_dict())

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "Music:\nNone.\n\nSound effects:\nNone.\n\nAmbience:\nNone.\n" in prompt


@pytest.mark.parametrize(("script", "error"), [
    (haunted(effect_track="ghost"), "Effect 1 in Shot 1 refers to unknown track 'ghost'"),
    (haunted(effect_track="halls"), "uses track 'halls', which is ambience, not a sound effect"),
    (haunted(ambience_track="whisper"), "uses track 'whisper', which is a sound effect, not ambience"),
    (haunted(music={"needed": True, "variation_of": "halls"}), "which is ambience, not music"),
    (haunted(music={"needed": True, "track": "theme", "variation_of": "theme"}), "not both"),
    (haunted(music={"needed": False, "variation_of": "theme"}), "isn't needed"),
])
def test_script_tracks_must_exist_and_be_of_their_kind(pipeline, sounds, kit, script, error):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(sounds)
    with pytest.raises(StepFailedError, match=error):
        pipeline.run(sounds, scene, "script")


def test_an_effect_track_lasts_as_long_as_the_track(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, haunted(effect_track="whisper"))

    [effect] = pipeline.script(sounds, scene).shots[0].sounds
    assert (effect.track, effect.duration_seconds) == ("whisper", 1.5)


# Steps


def test_an_effect_track_is_played_as_it_is(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, haunted(effect_track="whisper"))

    pipeline.run(sounds, scene, "sound_effect")

    assert kit.calls_of(ModelType.SOUND) == []
    take = pipeline.slot(sounds, scene, "sound_effect", shot="shot_01", effect="sfx_01").selected_take()
    assert (take.source, take.duration_seconds, take.media_key.endswith(".wav")) == ("track", 1.5, True)
    assert pipeline.take_path(sounds, scene, "sound_effect", shot="shot_01", effect="sfx_01").read_bytes() == wav(1.5)


def test_an_effect_track_still_has_to_start_within_its_shot(pipeline, sounds, kit):
    script = haunted(effect_track="whisper")
    script["shots"][0]["sounds"][0]["start_seconds"] = 4.0
    scene = scene_with(pipeline, sounds, kit, script)

    with pytest.raises(StepFailedError, match="starts at 4s but shot_01's clip is 4s"):
        pipeline.run(sounds, scene, "sound_effect")


def test_an_ambience_track_is_used_as_the_scenes_bed(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, haunted(ambience_track="halls"))

    pipeline.run(sounds, scene, "ambience")

    assert kit.calls_of(ModelType.SOUND) == []
    take = pipeline.slot(sounds, scene, "ambience").selected_take()
    assert (take.source, take.duration_seconds) == ("track", 6.0)


def test_a_replaced_track_makes_the_effect_using_it_stale(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, haunted(effect_track="whisper"))
    pipeline.run(sounds, scene, "sound_effect")

    pipeline.delete_track(sounds, "whisper")
    pipeline.add_track(sounds, "Whisper", wav(1.0), kind="effect")

    [status] = [s for s in pipeline.status(sounds, scene) if s.step == "sound_effect"]
    assert status.state == "stale"


# Music variations


def varied(description="Slower, in a minor key"):
    return haunted(music={"needed": True, "description": description, "variation_of": "theme"})


def test_music_can_be_a_variation_on_a_theme(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, varied())

    pipeline.run(sounds, scene, "music")

    [request] = kit.calls_of(ModelType.MUSIC)
    assert request.prompt.startswith(
        'A variation on the theme "Theme": Slow music box waltz. Slower, in a minor key. The scene: '
    )
    assert (request.duration_seconds, request.reference_audio) == (4, None)


def test_a_model_that_takes_a_reference_is_given_the_themes_audio(pipeline, sounds, kit, store):
    store.add_model(Model("kit", "kit-music-ref", ModelType.MUSIC, max_seconds=300, supports_audio_reference=True))
    pipeline.set_model(sounds, "music", "kit", "kit-music-ref")
    scene = scene_with(pipeline, sounds, kit, varied())

    pipeline.run(sounds, scene, "music")

    [request] = kit.calls_of(ModelType.MUSIC)
    assert request.reference_audio == wav(20.0)


def test_editing_the_theme_makes_its_variations_stale(pipeline, sounds, kit):
    scene = scene_with(pipeline, sounds, kit, varied())
    pipeline.run(sounds, scene, "music")

    pipeline.update_track(sounds, "theme", description="Fast music box polka")

    [status] = [s for s in pipeline.status(sounds, scene) if s.step == "music"]
    assert status.state == "stale"


# API


def test_api_tracks_take_a_kind_and_owner(client, pipeline, project_id):
    pipeline.add_location(project_id, "Crypt", "A damp stone crypt")
    tracks = f"/projects/{project_id}/tracks"
    created = client.post(tracks, data={"name": "Drip", "kind": "ambience", "owner_kind": "location",
                                        "owner_id": "crypt"}, files={"file": ("drip.wav", wav(1.0))})
    assert created.status_code == 201
    assert (created.json()["kind"], created.json()["owner"]) == ("ambience", {"kind": "location", "id": "crypt"})

    half = client.post(tracks, data={"name": "Bad", "owner_kind": "location"}, files={"file": ("b.wav", wav())})
    assert (half.status_code, half.json()["detail"]) == (400, "Give both owner_kind and owner_id, or neither")
    wrong = client.post(tracks, data={"name": "Bad", "kind": "noise"}, files={"file": ("b.wav", wav())})
    assert wrong.status_code == 422

    renamed = client.patch(f"{tracks}/drip", json={"name": "Drips"}).json()
    assert renamed["owner"] == {"kind": "location", "id": "crypt"}
    assert client.patch(f"{tracks}/drip", json={"owner": None}).json()["owner"] is None
