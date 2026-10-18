import base64
import random

import pydantic
import pytest
from conftest import KIT_PLATFORM, KIT_VOICES, QUIET_SPEECH

from server.clients.base_client import BaseClient
from server.clients.mock_client.mock_speech_client import MockSpeechClient
from server.clients.mock_client.mock_text_client import SUGGESTION_PROMPT_OPENING
from server.clients.mock_client.mock_text_client import VOICES_HEADING as MOCK_VOICES_HEADING
from server.constants.ai_platforms import ModelType
from server.production.steps.base_step import StepError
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
    assert request("voice", {"kind": "character", "index": 1}).target().voice == ""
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


def test_image_suggestion_uses_only_the_entry_and_the_style(pipeline, kit_defaults):
    kit_defaults.handlers[ModelType.IMAGE] = lambda image: b"png"

    suggestion = pipeline.suggest(request("image", {"kind": "character", "index": 0}))

    assert (suggestion.text, suggestion.image) == (None, b"png")
    [image] = kit_defaults.calls_of(ModelType.IMAGE)
    assert image.prompt == (
        "Character reference of Elias: An old keeper with a white beard. Full body, neutral pose, plain background."
        " Style: Muted film look"
    )
    assert image.aspect_ratio == "1:1"


def test_location_image_suggestion_has_the_projects_aspect_ratio(pipeline, kit_defaults):
    pipeline.suggest(request("image", {"kind": "location", "index": 0}))

    [image] = kit_defaults.calls_of(ModelType.IMAGE)
    assert image.prompt == (
        "Reference image of Lighthouse: A white tower on black rocks. No people. Style: Muted film look"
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


def test_existing_project_uses_its_chosen_models(pipeline, project_id, kit):
    # The catalog's defaults are still the mock platform's; the project chose the kit platform's models.
    kit.handlers[ModelType.TEXT] = lambda prompt: "Suggested premise"
    with_project = SuggestionRequest(field="premise", draft=request("premise").draft, project_id=project_id)

    assert pipeline.suggest(with_project).text == "Suggested premise"
    assert len(kit.calls_of(ModelType.TEXT)) == 1


def test_suggestions_save_nothing(pipeline, project_id, kit):
    before = pipeline.load_project(project_id)
    entry = {"kind": "character", "index": 0}
    pipeline.suggest(SuggestionRequest(field="image", draft=request("image", entry).draft, entry=entry,
                                       project_id=project_id))

    assert pipeline.load_project(project_id) == before


# Mock clients


def test_mock_text_client_replies_to_suggestions_with_text(store, monkeypatch):
    model = store.load_catalog().default_model(ModelType.TEXT)
    mock = BaseClient.get_client_class("mock", ModelType.TEXT)(model)
    monkeypatch.setattr(random, "choice", lambda options: options[-1])

    assert mock.generate(text_prompt(request("title"))) == mock.SUGGESTIONS[-1]
    assert mock.generate("Write the next scene") == mock.OUTPUTS[-1]


def test_mock_text_client_replies_to_voice_suggestions_with_a_listed_voice(store, monkeypatch):
    model = store.load_catalog().default_model(ModelType.TEXT)
    mock = BaseClient.get_client_class("mock", ModelType.TEXT)(model)
    monkeypatch.setattr(random, "choice", lambda options: options[-1])

    assert mock.generate(text_prompt(request("voice"), KIT_VOICES)) == "kit-bright"


def test_mock_suggests_mock_voices_by_seed(pipeline):
    seeded = SuggestionRequest.model_validate({"field": "voice", "draft": DRAFT, "seed": 7})

    suggestion = pipeline.suggest(seeded)

    voices = [voice.id for voice in MockSpeechClient.VOICES]
    assert (suggestion.text, suggestion.seed) == (random.Random(7).choice(voices), 7)
    assert pipeline.suggest(seeded).text == suggestion.text


def test_mock_images_are_png_files():
    mock = BaseClient.get_client_class("mock", ModelType.IMAGE)
    assert all(image.startswith(b"\x89PNG\r\n\x1a\n") for image in mock.OUTPUTS)


# API


def test_api_suggests_text(client, kit_defaults):
    kit_defaults.handlers[ModelType.TEXT] = lambda prompt: "A tired keeper"

    response = client.post("/suggestions", json={"field": "description", "draft": DRAFT,
                                                 "entry": {"kind": "character", "index": 0}})

    assert response.status_code == 200
    assert response.json() == {"field": "description", "text": "A tired keeper", "image_base64": None, "voice": None,
                               "seed": None}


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
        "voice": {"id": "kit-deep", "name": "Deep", "description": "A low older voice",
                  "sample_url": "https://voices.example/kit-deep.mp3"},
        "seed": None,
    }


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
