import json

from server.clients.mock_client.mock_client import MockClient, mock_model, pick
from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType

# Each output is a complete scene script, so the production pipeline can run end to end on Mock. Its lines are all
# narration, with no dialogue: a dialogue shot needs lip sync, and a lip sync model finds no face in a mock picture.
_SCRIPTS = (
    {
        "summary": "Mara drifts toward a glowing planet and decides to answer its signal.",
        "music": {"needed": True, "description": "Slow, distant ambient synths"},
        "ambience": {"needed": True, "description": "The low hum of a spacesuit's life support"},
        "new_characters": [
            {"id": "mara", "name": "Mara", "description": "A lone astronaut in a scuffed white suit"},
        ],
        "new_locations": [
            {"id": "orbit", "name": "Orbit", "description": "Silent space above a glowing violet planet"},
        ],
        "shots": [
            {
                "visual": "Mara floats in silence, the violet planet filling the frame behind her",
                "camera": "wide, slow push in",
                "location": "orbit",
                "characters": ["mara"],
                "line": "Nobody has answered a signal from out here in forty years.",
                "speaker": None,
                "line_kind": "narration",
                "seconds": 6,
                "sounds": [
                    {"description": "Slow breathing inside a helmet", "start_seconds": 0.0, "duration_seconds": 3.0},
                ],
            },
            {
                "visual": "Close on Mara's visor, the planet's glow reflected in it",
                "camera": "close-up",
                "location": "orbit",
                "characters": ["mara"],
                "line": "Then I'll be the first.",
                "speaker": None,
                "line_kind": "narration",
                "sounds": [
                    {"description": "A faint radio signal crackles", "start_seconds": 1.0, "duration_seconds": 1.5},
                ],
            },
        ],
    },
    {
        "summary": "Kai and Rhea face off on a rain-soaked rooftop and agree to a truce.",
        "music": {"needed": False, "description": ""},
        "ambience": {"needed": True, "description": "Heavy rain on a rooftop, city traffic far below"},
        "new_characters": [
            {"id": "kai", "name": "Kai", "description": "A wiry courier in a soaked red jacket"},
            {"id": "rhea", "name": "Rhea", "description": "A calm detective in a long grey coat"},
        ],
        "new_locations": [
            {"id": "rooftop", "name": "Rooftop", "description": "A rain-soaked city rooftop at dawn"},
        ],
        "shots": [
            {
                "visual": "Kai and Rhea stand at opposite edges of the rooftop in the rain",
                "camera": "wide, static",
                "location": "rooftop",
                "characters": ["kai", "rhea"],
                "line": "",
                "speaker": None,
                "line_kind": "narration",
                "seconds": 6,
                "sounds": [
                    {"description": "A roll of distant thunder", "start_seconds": 1.0, "duration_seconds": 2.0},
                ],
            },
            {
                "visual": "Rhea lowers her hand, rain running off her coat",
                "first_frame": "Rhea holds her hand out towards Kai, rain running off her sleeve",
                "camera": "medium shot",
                "location": "rooftop",
                "characters": ["rhea"],
                "line": "Rhea knew they would both lose if they kept this up.",
                "speaker": None,
                "line_kind": "narration",
            },
            {
                "visual": "Kai hesitates, then nods",
                "camera": "close-up",
                "location": "rooftop",
                "characters": ["kai"],
                "line": "So Kai agreed to a truce, until sunrise.",
                "speaker": None,
                "line_kind": "narration",
            },
        ],
    },
    {
        "summary": "An old lighthouse keeper finds a message in a bottle addressed to him.",
        "music": {"needed": True, "description": "Gentle piano with the sound of waves"},
        "ambience": {"needed": False, "description": ""},
        "new_characters": [
            {"id": "elias", "name": "Elias", "description": "An old lighthouse keeper with a white beard"},
        ],
        "new_locations": [
            {"id": "lighthouse", "name": "Lighthouse", "description": "A lonely lighthouse on a rocky shore"},
        ],
        "shots": [
            {
                "visual": "Elias walks the rocky shore below the lighthouse at dusk",
                "camera": "wide, tracking",
                "location": "lighthouse",
                "characters": ["elias"],
                "line": "Every evening, the sea brings something back.",
                "speaker": None,
                "line_kind": "narration",
                "sounds": [
                    {"description": "Waves crashing on rocks", "start_seconds": 0.0, "duration_seconds": 3.0},
                ],
            },
            {
                "visual": "Elias unrolls a damp letter and reads his own name",
                "camera": "insert shot on the letter",
                "location": "lighthouse",
                "characters": ["elias"],
                "line": "Tonight, it brought my name.",
                "speaker": None,
                "line_kind": "narration",
                "sounds": [
                    {"description": "Damp paper unfolding", "start_seconds": 0.5, "duration_seconds": 1.0},
                ],
            },
        ],
    },
)


# Replies to field suggestions (server/production/suggestions.py), whatever the field but a voice.
_SUGGESTIONS = (
    "A lighthouse keeper finds a message in a bottle addressed to him, written in his own hand.",
    "Muted film look, handheld camera, cold blue light with warm practical lamps.",
    "Mara Voss",
)
# The start of every suggestion prompt (PROMPT_OPENING in server/production/suggestions.py).
SUGGESTION_PROMPT_OPENING = "You are helping to set up a movie project."
# Heads the voices a voice suggestion chooses from, one "- <id>: ..." per line (VOICES_HEADING there).
VOICES_HEADING = "Voices to choose from (ID: name, description):"


class MockTextClient(MockClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (mock_model("mock-text", ModelType.TEXT),)
    OUTPUTS =tuple(json.dumps(script, indent=2) for script in _SCRIPTS)
    SUGGESTIONS = _SUGGESTIONS

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        if input_data.prompt.startswith(SUGGESTION_PROMPT_OPENING):
            voices = _listed_voices(input_data.prompt)
            return pick(voices or self.SUGGESTIONS, seed)
        return super().generate(input_data, seed)


def _listed_voices(prompt: str) -> list[str]:
    """The IDs of the voices a voice suggestion prompt lists, or none for other prompts."""
    if VOICES_HEADING not in prompt:
        return []
    ids = []
    for line in prompt.split(VOICES_HEADING, 1)[1].strip().splitlines():
        if not line.startswith("- "):
            break
        ids.append(line[2:].split(":", 1)[0].strip())
    return ids
