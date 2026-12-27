import base64
import random

import pydantic
import pytest
from conftest import KIT_PLATFORM, KIT_VOICES, QUIET_SPEECH, wav

from server.clients.errors import ProviderError
from server.clients.mock_client.mock_image_client import MockImageClient
from server.clients.mock_client.mock_speech_client import MockSpeechClient
from server.clients.mock_client.mock_text_client import SUGGESTION_PROMPT_OPENING, MockTextClient, suggestions_for
from server.clients.mock_client.mock_text_client import VOICES_HEADING as MOCK_VOICES_HEADING
from server.clients.payloads import TextInput
from server.clients.rate_limits import asked_again
from server.constants.ai_platforms import Model, ModelType
from server.production.steps.base_step import StepError
from server.production.steps.reference_image_step import DESCRIPTION_FIRST_STYLED
from server.production.steps.shot_prompt import ONE_PICTURE
from server.production.suggestions import (
    PROMPT_OPENING,
    VOICES_HEADING,
    SuggestionRequest,
    offered_voice,
    parse_text,
    text_prompt,
)

DRAFT = {
    "title": "The Keeper",
    "premise": "An old keeper finds a letter in a bottle.",
    "style": "Muted film look",
    "aspect_ratio": "16:9",
    "characters": [
        {"name": "Elias", "description": "An old keeper with a white beard"},
        {"name": "", "description": ""},
    ],
    "locations": [{"name": "Lighthouse", "description": "A white tower on black rocks"}],
}


def request(field, entry=None, **changes):
    return SuggestionRequest.model_validate({"field": field, "draft": {**DRAFT, **changes}, "entry": entry})


@pytest.fixture
def kit_defaults(store, kit, kit_catalog):
    """New projects (and suggestions without a project) use the kit platform."""
    store.set_default_model(KIT_PLATFORM, "kit-text")
    store.set_default_model(KIT_PLATFORM, "kit-image")
    store.set_default_model(KIT_PLATFORM, "kit-speech")
    return kit


# Requests


def test_project_fields_take_no_entry_and_entry_fields_need_one():
    with pytest.raises(pydantic.ValidationError, match="takes no entry"):
        request("title", {"kind": "character", "index": 0})
    with pytest.raises(pydantic.ValidationError, match="needs an entry"):
        request("description")
    with pytest.raises(pydantic.ValidationError, match="no location 1"):
        request("name", {"kind": "location", "index": 1})


def test_voices_are_for_characters_or_without_an_entry_the_narrator():
    assert request("voice").entry is None
    assert request("voice", {"kind": "character", "index": 1}).target_character().voice == ""
    with pytest.raises(pydantic.ValidationError, match="not a location"):
        request("voice", {"kind": "location", "index": 0})
    with pytest.raises(pydantic.ValidationError, match="no character 2"):
        request("voice", {"kind": "character", "index": 2})


# Text prompts


def test_text_prompt_has_the_whole_draft():
    prompt = text_prompt(request("style"))

    assert prompt.startswith(PROMPT_OPENING)
    for value in ("The Keeper", "An old keeper finds", "Muted film look", "16:9", "Elias", "An old keeper with",
                  "Lighthouse", "A white tower"):
        assert value in prompt
    assert "It currently reads: Muted film look" in prompt


def test_text_prompt_for_an_empty_field_asks_for_a_new_value():
    prompt = text_prompt(request("title", title="  "))

    assert "Title: (not filled in yet)" in prompt
    assert "It's empty" in prompt


def test_text_prompt_marks_the_entry_to_fill_in():
    prompt = text_prompt(request("name", {"kind": "character", "index": 1}))

    assert "1. Elias: An old keeper with a white beard\n" in prompt
    assert "2. (not filled in yet): (not filled in yet)   <- the one to fill in" in prompt
    assert "a name for the marked character" in prompt
    assert "different from the other characters' names" in prompt


VOICED = [
    {"name": "Elias", "description": "An old keeper with a white beard", "voice": "kit-deep"},
    {"name": "Nell", "description": "His granddaughter, ten years old"},
]


def test_voice_prompt_lists_the_offered_voices_and_the_ones_taken():
    prompt = text_prompt(request("voice", {"kind": "character", "index": 1}, characters=VOICED), KIT_VOICES)

    assert prompt.startswith(PROMPT_OPENING)
    assert "a voice for the marked character" in prompt
    assert "1. Elias: An old keeper with a white beard (voice: kit-deep)\n" in prompt
    assert "2. Nell: His granddaughter, ten years old   <- the one to fill in" in prompt
    assert "Narrator's voice: (not filled in yet)\n" in prompt
    assert (f"{VOICES_HEADING}\n- kit-voice: Kit, A plain test voice\n- kit-deep: Deep, A low older voice\n"
            "- kit-bright: Bright, A light young voice\n") in prompt
    assert "It has no voice yet" in prompt
    assert "clearly different from the voices the other speakers have" in prompt
    assert "Reply with only the voice's ID" in prompt


def test_voice_prompt_for_the_narrator_marks_the_narrator():
    prompt = text_prompt(request("voice", characters=VOICED, narrator_voice="kit-voice"), KIT_VOICES)

    assert "a voice for the narrator" in prompt
    assert "Narrator's voice: kit-voice   <- the one to fill in" in prompt
    assert "It currently has the voice kit-voice" in prompt
    assert "<- the one to fill in" not in prompt.split("Narrator's voice")[0]


def test_other_prompts_leave_voices_out():
    prompt = text_prompt(request("description", {"kind": "character", "index": 1}, characters=VOICED))

    assert "kit-deep" not in prompt
    assert VOICES_HEADING not in prompt


@pytest.mark.parametrize(("reply", "voice_id"), [("kit-deep", "kit-deep"), ("KIT-DEEP", "kit-deep"),
                                                 ("Bright", "kit-bright")])
def test_offered_voice_matches_ids_and_names(reply, voice_id):
    assert offered_voice(reply, KIT_VOICES).id == voice_id


def test_a_voice_that_isnt_offered_is_an_error():
    with pytest.raises(StepError, match="isn't offered: Morgan Freeman"):
        offered_voice("Morgan Freeman", KIT_VOICES)


def test_mock_text_client_recognizes_suggestion_prompts():
    assert SUGGESTION_PROMPT_OPENING == PROMPT_OPENING
    assert MOCK_VOICES_HEADING == VOICES_HEADING


@pytest.mark.parametrize(("reply", "text"), [
    ("  A quiet storm  ", "A quiet storm"),
    ('"The Keeper"', "The Keeper"),
    ("```\nNoir, rain, neon\n```", "Noir, rain, neon"),
    ("It's 'fine'", "It's 'fine'"),
])
def test_replies_are_cleaned_up(reply, text):
    assert parse_text(reply) == text


@pytest.mark.parametrize("reply", ["", "  ", '""', "```\n```"])
def test_empty_reply_is_an_error(reply):
    with pytest.raises(StepError, match="empty"):
        parse_text(reply)


# Making suggestions


def test_text_suggestion_uses_the_default_text_model_without_a_project(pipeline, kit_defaults):
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "The Last Light"

    suggestion = pipeline.suggest(request("title"))

    assert (suggestion.field, suggestion.text, suggestion.image) == ("title", "The Last Light", None)
    assert kit_defaults.calls_of(ModelType.TEXT) == [text_prompt(request("title"))]


def test_a_suggestion_waits_a_minute_at_most_for_a_reply_already_taken(client, kit_defaults, clock):
    looks = []

    def unavailable():
        looks.append(clock.now)
        raise ProviderError("busy", "Kit: HTTP 503", passing=True)

    # As OpenAI's text client asks about a reply, which it waits for much longer than the page does.
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: asked_again(unavailable, 3600)
    response = client.post("/suggestions", json={"field": "title", "draft": DRAFT})

    assert (response.status_code, response.json()["kind"]) == (502, "busy")
    assert looks == [0, 10, 30, 60]


def test_image_suggestion_uses_only_the_entry_and_the_style(pipeline, kit_defaults):
    kit_defaults.handlers[ModelType.IMAGE] = lambda image: b"png"

    suggestion = pipeline.suggest(request("image", {"kind": "character", "index": 0}))

    assert (suggestion.text, suggestion.image) == (None, b"png")
    [image] = kit_defaults.calls_of(ModelType.IMAGE)
    assert image.prompt == (
        "Character reference of Elias: An old keeper with a white beard. Full body, neutral pose, plain background."
        f" Style: Muted film look{DESCRIPTION_FIRST_STYLED}\n{ONE_PICTURE}"
    )
    assert image.aspect_ratio == "1:1"


def test_location_image_suggestion_has_the_projects_aspect_ratio(pipeline, kit_defaults):
    pipeline.suggest(request("image", {"kind": "location", "index": 0}))

    [image] = kit_defaults.calls_of(ModelType.IMAGE)
    assert image.prompt == (
        "Reference image of Lighthouse: A white tower on black rocks. No people. Style: Muted film look"
        f"{DESCRIPTION_FIRST_STYLED}\n{ONE_PICTURE}"
    )
    assert image.aspect_ratio == "16:9"


def test_image_suggestion_needs_a_name_or_description(pipeline, kit_defaults):
    with pytest.raises(ValueError, match="name or description"):
        pipeline.suggest(request("image", {"kind": "character", "index": 1}))
    assert kit_defaults.calls == []


def test_voice_suggestion_chooses_from_the_default_speech_models_voices(pipeline, kit_defaults):
    prompts = []
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: prompts.append(prompt) or '"kit-bright"'
    voice_request = request("voice", {"kind": "character", "index": 1}, characters=VOICED)

    suggestion = pipeline.suggest(voice_request)

    assert (suggestion.field, suggestion.text, suggestion.voice) == ("voice", "kit-bright", KIT_VOICES[2])
    assert prompts == [text_prompt(voice_request, KIT_VOICES)]


def test_voice_suggestion_refuses_a_voice_that_isnt_offered(pipeline, kit_defaults):
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "hush"

    with pytest.raises(StepError, match="isn't offered"):
        pipeline.suggest(request("voice"))


def test_existing_project_suggests_voices_of_its_voice_model(pipeline, project_id, kit):
    pipeline.set_model(project_id, "voice", QUIET_SPEECH.platform, QUIET_SPEECH.id)
    kit.handlers[ModelType.TEXT] = lambda prompt: "hush"
    narrator = SuggestionRequest(field="voice", draft=request("voice").draft, project_id=project_id)

    assert pipeline.suggest(narrator).text == "hush"


def test_draft_suggestions_use_the_models_chosen_in_the_draft(pipeline, kit, kit_catalog):
    # The catalog's defaults are the mock platform's; the draft chose the kit platform's text and speech models.
    kit.handlers[ModelType.TEXT] = lambda prompt: "kit-deep"
    models = {"text": {"platform": "kit", "model_id": "kit-text"},
              "speech": {"platform": "kit", "model_id": "kit-speech"}}
    voice = SuggestionRequest.model_validate({"field": "voice", "draft": DRAFT, "models": models})

    assert pipeline.suggest(voice).text == "kit-deep"
    assert len(kit.calls_of(ModelType.TEXT)) == 1


def test_draft_models_must_suit_their_type(pipeline, kit, kit_catalog):
    models = {"text": {"platform": "kit", "model_id": "kit-image"}}
    with pytest.raises(ValueError, match="The text model needs a text model, not image"):
        pipeline.suggest(SuggestionRequest.model_validate({"field": "title", "draft": DRAFT, "models": models}))
    with pytest.raises(pydantic.ValidationError, match="only for drafts"):
        SuggestionRequest.model_validate({"field": "title", "draft": DRAFT, "models": models, "project_id": "x"})


def test_only_scripts_ask_the_model_to_reason(pipeline, project_id, kit):
    # A suggestion is a few lines; reasoning first made one take 5,000 tokens instead of 50.
    pipeline.suggest(SuggestionRequest(field="premise", draft=request("premise").draft, project_id=project_id))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    assert kit.reasoning == [False, True]


def test_existing_project_uses_its_chosen_models(pipeline, project_id, kit):
    # The catalog's defaults are still the mock platform's; the project chose the kit platform's models.
    kit.handlers[ModelType.TEXT] = lambda prompt: "Suggested premise"
    with_project = SuggestionRequest(field="premise", draft=request("premise").draft, project_id=project_id)

    assert pipeline.suggest(with_project).text == "Suggested premise"
    assert len(kit.calls_of(ModelType.TEXT)) == 1


def test_suggestions_save_nothing(pipeline, project_id, kit):
    before = pipeline.load_project(project_id)
    entry = {"kind": "character", "index": 0}
    pipeline.suggest(SuggestionRequest.model_validate(
        {"field": "image", "draft": request("image", entry).draft, "entry": entry, "project_id": project_id}
    ))

    assert pipeline.load_project(project_id) == before


# Mock clients


def test_mock_text_client_replies_to_suggestions_with_text(store, monkeypatch):
    model = store.load_catalog().default_model(ModelType.TEXT)
    mock = MockTextClient(model)
    monkeypatch.setattr(random, "choice", lambda options: options[-1])

    assert mock.generate(TextInput(text_prompt(request("title")))) == mock.SUGGESTIONS["a title"][-1]
    assert mock.generate(TextInput("Write the next scene")) == mock.OUTPUTS[-1]


@pytest.mark.parametrize(("suggestion", "options"), [
    (lambda: request("title"), "a title"),
    (lambda: request("premise"), "the premise"),
    (lambda: request("style"), "the visual style"),
    (lambda: request("name", {"kind": "character", "index": 1}), "a name for the marked character"),
    (lambda: request("description", {"kind": "character", "index": 1}), "a description of the marked character"),
    (lambda: request("name", {"kind": "location", "index": 0}), "a name for the marked location"),
    (lambda: request("description", {"kind": "location", "index": 0}), "a description of the marked location"),
    (lambda: request("name", {"kind": "prop", "index": 0}, props=[{}]), "a name for the marked prop"),
    (lambda: request("description", {"kind": "prop", "index": 0}, props=[{}]), "a description of the marked prop"),
    (lambda: track_request("name", 0), "a name for the marked music track"),
    (lambda: track_request("description", 0), "a description of the marked music track"),
    (lambda: track_request("name", 1), "a name for the marked sound effect"),
    (lambda: track_request("description", 1), "a description of the marked sound effect"),
    (lambda: track_request("name", 2), "a name for the marked ambience"),
    (lambda: track_request("description", 2), "a description of the marked ambience"),
])
def test_mock_text_client_suggests_from_the_fields_own_options(suggestion, options):
    assert suggestions_for(text_prompt(suggestion())) == MockTextClient.SUGGESTIONS[options]


def test_mock_text_client_replies_to_voice_suggestions_with_a_listed_voice(store, monkeypatch):
    model = store.load_catalog().default_model(ModelType.TEXT)
    mock = MockTextClient(model)
    monkeypatch.setattr(random, "choice", lambda options: options[-1])

    assert mock.generate(TextInput(text_prompt(request("voice"), KIT_VOICES))) == "kit-bright"


def test_mock_suggests_mock_voices_by_seed(pipeline):
    seeded = SuggestionRequest.model_validate({"field": "voice", "draft": DRAFT, "seed": 7})

    suggestion = pipeline.suggest(seeded)

    voices = [voice.id for voice in MockSpeechClient.VOICES]
    assert (suggestion.text, suggestion.seed) == (random.Random(7).choice(voices), 7)
    assert pipeline.suggest(seeded).text == suggestion.text


def test_mock_images_are_png_files():
    mock = MockImageClient
    assert all(image.startswith(b"\x89PNG\r\n\x1a\n") for image in mock.OUTPUTS)


# API


def test_api_suggests_text(client, kit_defaults):
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "A tired keeper"

    response = client.post("/suggestions", json={"field": "description", "draft": DRAFT,
                                                 "entry": {"kind": "character", "index": 0}})

    assert response.status_code == 200
    assert response.json() == {"field": "description", "text": "A tired keeper", "image_base64": None,
                               "audio_base64": None, "audio_extension": None, "duration_seconds": None,
                               "voice": None, "seed": None, "cost": None, "currency": "USD"}


def test_api_suggests_images_base64_encoded(client, kit_defaults):
    kit_defaults.handlers[ModelType.IMAGE] = lambda image: b"\x89PNG image"

    response = client.post("/suggestions", json={"field": "image", "draft": DRAFT,
                                                 "entry": {"kind": "location", "index": 0}})

    assert response.json()["text"] is None
    assert base64.b64decode(response.json()["image_base64"]) == b"\x89PNG image"


def test_api_suggests_voice_ids(client, kit_defaults):
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "kit-deep"

    response = client.post("/suggestions", json={"field": "voice", "draft": {**DRAFT, "characters": VOICED}})

    assert response.json() == {
        "field": "voice", "text": "kit-deep", "image_base64": None,
        "audio_base64": None, "audio_extension": None, "duration_seconds": None,
        "voice": {"id": "kit-deep", "name": "Deep", "description": "A low older voice",
                  "sample_url": "https://voices.example/kit-deep.mp3"},
        "seed": None, "cost": None, "currency": "USD",
    }


# Tracks

TRACKS = [
    {"name": "Theme", "description": "A slow music box waltz", "kind": "music", "seconds": 30},
    {"name": "Footsteps", "kind": "effect", "seconds": 2, "owner": {"kind": "character", "index": 0}},
    {"name": "Surf", "description": "Waves on rocks", "kind": "ambience", "seconds": 8,
     "owner": {"kind": "location", "index": 0}},
]


def track_request(field, track, **changes):
    draft = {**DRAFT, "tracks": TRACKS, **changes}
    return SuggestionRequest.model_validate({"field": field, "draft": draft, "track": track})


@pytest.fixture
def kit_audio(kit_defaults, store):
    """Suggestions without a project use the kit music and sound models, which return real audio."""
    store.set_default_model(KIT_PLATFORM, "kit-music")
    store.set_default_model(KIT_PLATFORM, "kit-sound")
    kit_defaults.handlers[ModelType.MUSIC] = lambda music: wav(music.duration_seconds)
    kit_defaults.handlers[ModelType.SOUND] = lambda sound: wav(sound.duration_seconds)
    return kit_defaults


def test_audio_belongs_to_a_track_and_tracks_have_no_images():
    with pytest.raises(pydantic.ValidationError, match="needs a track"):
        request("audio")
    with pytest.raises(pydantic.ValidationError, match="A track has no image"):
        track_request("image", 0)
    with pytest.raises(pydantic.ValidationError, match="no track 3"):
        track_request("audio", 3)
    with pytest.raises(pydantic.ValidationError, match="not both"):
        SuggestionRequest.model_validate({"field": "name", "draft": {**DRAFT, "tracks": TRACKS}, "track": 0,
                                          "entry": {"kind": "character", "index": 0}})


def test_a_draft_tracks_owner_must_be_in_the_draft():
    owned_by_nobody = [{"name": "Drip", "owner": {"kind": "prop", "index": 0}}]
    with pytest.raises(pydantic.ValidationError, match="Track 1 belongs to prop 0, which isn't there"):
        track_request("audio", 0, tracks=owned_by_nobody)


def test_music_is_made_by_the_music_model_as_long_as_the_track_asks(pipeline, kit_audio):
    suggestion = pipeline.suggest(track_request("audio", 0))

    [music] = kit_audio.calls_of(ModelType.MUSIC)
    assert (music.prompt, music.duration_seconds, music.reference_audio) == (
        "Theme. A slow music box waltz", 30, None,
    )
    assert (suggestion.audio, suggestion.audio_extension, suggestion.audio_seconds) == (wav(30), ".wav", 30.0)


def test_effects_are_made_by_the_sound_model_and_ambience_loops(pipeline, kit_audio):
    pipeline.suggest(track_request("audio", 1))
    pipeline.suggest(track_request("audio", 2))

    effect, ambience = kit_audio.calls_of(ModelType.SOUND)
    assert (effect.prompt, effect.duration_seconds, effect.loop) == ("Footsteps", 2, False)
    assert ambience.prompt == "Surf. Waves on rocks. Continuous background ambience with no music or speech."
    assert (ambience.duration_seconds, ambience.loop) == (8, True)
    assert kit_audio.calls_of(ModelType.MUSIC) == []


@pytest.mark.parametrize(("track", "error"), [
    ({"kind": "effect", "seconds": 2}, "name or description"),
    ({"name": "Thud", "kind": "effect"}, "Give the track a length"),
    ({"name": "Thud", "kind": "effect", "seconds": 11}, "The track is 11s but kit/kit-sound makes at most 10s"),
])
def test_audio_is_checked_before_calling_the_model(pipeline, kit_audio, track, error):
    with pytest.raises(ValueError, match=error):
        pipeline.suggest(track_request("audio", 0, tracks=[track]))
    assert kit_audio.calls == []


def test_audio_that_isnt_audio_is_refused(pipeline, kit_audio):
    kit_audio.handlers[ModelType.MUSIC] = lambda music: b"not audio"

    with pytest.raises(StepError, match="audio can't be used"):
        pipeline.suggest(track_request("audio", 0))


def test_existing_project_makes_audio_with_its_own_models(pipeline, project_id, store, kit):
    store.add_model(Model(KIT_PLATFORM, "kit-sound-long", ModelType.SOUND, max_seconds=60))
    pipeline.set_model(project_id, "ambience", KIT_PLATFORM, "kit-sound-long")
    kit.handlers[ModelType.SOUND] = lambda sound: wav(sound.duration_seconds)
    # Longer than the default sound model makes, but not the project's ambience model.
    draft = {**DRAFT, "tracks": [{"name": "Surf", "kind": "ambience", "seconds": 40}]}
    long_surf = SuggestionRequest.model_validate({"field": "audio", "draft": draft, "track": 0,
                                                  "project_id": project_id})

    assert pipeline.suggest(long_surf).audio_seconds == 40.0


def test_text_prompt_for_a_track_marks_it_and_lists_owners():
    prompt = text_prompt(track_request("description", 1))

    assert "a description of the marked sound effect" in prompt
    assert "1. music, Theme: A slow music box waltz\n" in prompt
    assert ("2. sound effect, Footsteps: (not filled in yet) (belongs to character 1, Elias)"
            "   <- the one to fill in\n") in prompt
    assert "3. ambience, Surf: Waves on rocks (belongs to location 1, Lighthouse)\n" in prompt
    assert "It's empty" in prompt


def test_text_prompt_for_a_tracks_name_asks_for_a_different_one():
    prompt = text_prompt(track_request("name", 0))

    assert "a name for the marked music track" in prompt
    assert "It currently reads: Theme" in prompt
    assert "different from the other tracks' names" in prompt


def test_api_suggests_audio_base64_encoded(client, kit_audio):
    response = client.post("/suggestions", json={"field": "audio", "draft": {**DRAFT, "tracks": TRACKS},
                                                 "track": 1})

    assert base64.b64decode(response.json()["audio_base64"]) == wav(2)
    assert (response.json()["audio_extension"], response.json()["duration_seconds"]) == (".wav", 2.0)
    assert response.json()["text"] is None


def test_api_suggestion_errors(client, kit_defaults):
    first, blank = {"kind": "character", "index": 0}, {"kind": "character", "index": 1}
    assert client.post("/suggestions", json={"field": "title", "draft": DRAFT, "entry": first}).status_code == 422
    assert client.post("/suggestions", json={"field": "plot", "draft": DRAFT}).status_code == 422
    missing = client.post("/suggestions", json={"field": "title", "draft": DRAFT, "project_id": "nope"})
    assert (missing.status_code, missing.json()["detail"]) == (404, "No project 'nope'")
    assert client.post("/suggestions", json={"field": "image", "draft": DRAFT, "entry": blank}).status_code == 400
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "  "
    empty = client.post("/suggestions", json={"field": "title", "draft": DRAFT})
    assert (empty.status_code, empty.json()["detail"]) == (409, "The model's suggestion is empty")
