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


# Replies to field suggestions (server/production/suggestions.py) but a voice's, by the field the prompt asks for
# ("Suggest <ask>."). Each key is the start of an ask: those of _PROJECT_ASKS and _ENTRY_ASKS there, and the track
# steps' name_ask and description_ask.
_SUGGESTIONS = {
    "a title": (
        "The Keeper's Letter",
        "Signal From Violet",
        "Until Sunrise",
        "The Last Ferry",
        "Salt and Static",
        "A Map of Small Lights",
        "Night Shift at the Observatory",
        "What the Tide Kept",
    ),
    "the premise": (
        "A lighthouse keeper finds a message in a bottle addressed to him, written in his own hand.",
        "A lone astronaut answers a signal from a planet that should have no one on it.",
        "A courier and a detective, sworn enemies, must share a rooftop until the storm passes.",
        "A night-shift baker discovers that every loaf she shapes predicts the next morning's headline.",
        "Two estranged sisters drive their late father's ice cream truck across the desert to scatter his ashes.",
        "A museum guard realises one of the portraits has started to age.",
        "A girl trains a crow to steal back the things her town has lost.",
        "The last ferry of the season leaves one passenger stranded on an island that isn't on any map.",
    ),
    "the visual style": (
        "Muted film look, handheld camera, cold blue light with warm practical lamps.",
        "Crisp anamorphic widescreen, slow dolly moves, saturated neon against deep shadows.",
        "Soft pastel animation, flat colours and hand-drawn textures, gentle morning light.",
        "Grainy 16mm documentary feel, natural light, long static takes.",
        "High-contrast black and white, hard side light, low angles in the style of film noir.",
        "Warm golden-hour palette, shallow depth of field, floating steadicam shots.",
        "Stop-motion miniature look, tilt-shift focus, tactile felt and wood surfaces.",
        "Clean commercial look, bright even studio light, bold primary colours.",
    ),
    "a name for the marked character": (
        "Mara Voss", "Elias Thorne", "Kai Okafor", "Rhea Lindqvist", "Juno Park", "Tomas Reyes", "Odette Lark",
        "Wren Calloway",
    ),
    "a description of the marked character": (
        "A wiry courier in his twenties, soaked red jacket, shaved head, quick to grin and quicker to run.",
        "A calm detective in her forties, long grey coat, silver-streaked bun, never raises her voice.",
        "An old lighthouse keeper with a white beard, thick wool sweater and cracked hands; patient and stubborn.",
        "A lone astronaut in a scuffed white suit, cropped dark hair, tired eyes; curious despite herself.",
        "A ten-year-old girl in oversized rain boots and a yellow raincoat, freckled, fiercely loyal.",
        "A tall museum guard in a navy uniform, neat moustache, reading glasses on a chain; quietly romantic.",
        "A retired circus strongman, bald, barrel-chested, in braces and rolled sleeves; gentle with everyone.",
        "A night-shift baker in her thirties, flour on her apron, hair tied in a red scarf; sharp and superstitious.",
    ),
    "a name for the marked location": (
        "Lighthouse", "Rooftop", "Orbit", "Night Bakery", "Desert Highway", "Portrait Gallery", "Harbour Market",
        "Forest Clearing",
    ),
    "a description of the marked location": (
        "A lonely white lighthouse on black rocks, waves breaking below, a single lamp turning at dusk.",
        "A rain-soaked city rooftop at dawn, water tanks and humming vents, the skyline in grey haze.",
        "Silent space above a glowing violet planet, stars sharp and unmoving.",
        "A tiny bakery at 3 a.m., steam on the windows, flour in the air, one bare bulb over the counter.",
        "An empty two-lane highway through red desert at noon, heat shimmer, a lone gas station sign.",
        "A long museum gallery after closing, gilt frames in pools of light, polished parquet floor.",
        "A crowded harbour market at sunrise, striped awnings, crates of fish on ice, gulls overhead.",
        "A mossy forest clearing in late afternoon, shafts of light through tall pines, a fallen log.",
    ),
    "a name for the marked prop": (
        "Message in a Bottle", "Brass Compass", "Red Umbrella", "Pocket Radio", "Ice Cream Truck", "Silver Key",
        "Old Polaroid", "Fizz Can",
    ),
    "a description of the marked prop": (
        "A green glass bottle, palm-sized, cork stopper, a rolled yellowed letter tied with string inside.",
        "A brass pocket compass with a scratched lid and a cracked glass face, on a short chain.",
        "A large red umbrella with a curved wooden handle and one bent spoke.",
        "A small cream-coloured transistor radio with a chrome dial and a telescopic antenna.",
        "A pastel blue vintage ice cream truck with a striped awning and a painted cone on its side.",
        "A long silver skeleton key with an ornate looped head, tarnished at the teeth.",
        "A faded square instant photo in a white frame, curling at the corners.",
        "A slim aluminium soda can, bright orange with a white wave logo and beads of condensation.",
    ),
    "a name for the marked music track": (
        "Main Theme", "Night Drive", "Sunrise Waltz", "Chase", "Lullaby", "End Credits", "Fizz Jingle",
        "Distant Signal",
    ),
    "a description of the marked music track": (
        "Slow, distant ambient synths with a soft pulse, calm and lonely.",
        "Gentle solo piano in a minor key, slow tempo, wistful.",
        "A music box waltz in three-four time, delicate and a little eerie.",
        "Driving percussion and staccato strings at a fast tempo, tense and urgent.",
        "Upbeat ukulele and whistling at a bouncy tempo, cheerful and bright.",
        "Warm orchestral swell with French horns and strings, hopeful and broad.",
        "Lo-fi hip hop beat with mellow electric piano, relaxed and late-night.",
        "Sparse acoustic guitar fingerpicking with light brushes on a snare, nostalgic.",
    ),
    "a name for the marked sound effect": (
        "Footsteps", "Door Creak", "Radio Crackle", "Thunder", "Glass Clink", "Can Opening", "Page Turn", "Whoosh",
    ),
    "a description of the marked sound effect": (
        "Slow footsteps in leather boots on a wooden floor, close and dry.",
        "An old wooden door creaking open, a long low groan that rises at the end.",
        "A faint radio signal crackling through static, fading in and out.",
        "A distant roll of thunder that starts low and rumbles away over a few seconds.",
        "Two glasses clinking, bright and short, with a soft ring that fades.",
        "A soda can snapping open with a sharp hiss of fizz.",
        "A single page of thick paper turning, crisp and close.",
        "A fast airy whoosh passing from left to right.",
    ),
    "a name for the marked ambience": (
        "Surf", "City Rain", "Night Forest", "Busy Market", "Spaceship Hum", "Empty Gallery", "Bakery Kitchen",
        "Desert Wind",
    ),
    "a description of the marked ambience": (
        "Waves breaking on rocks nearby, with gulls far off and a steady wind.",
        "Heavy rain on a rooftop, gutters overflowing, city traffic far below.",
        "Crickets and frogs close by, an owl in the distance, leaves stirring in a light breeze.",
        "A busy outdoor market: chatter all around, vendors calling, carts rattling past.",
        "The low steady hum of a spacecraft's life support, with occasional soft beeps.",
        "A large empty room after hours: air conditioning hum, a distant clock, faint echoes.",
        "A small kitchen at night: an oven fan whirring, a ticking timer, a radio murmuring in the next room.",
        "A dry wind across open desert, sand hissing, a far-off truck passing once.",
    ),
}
# The start of every suggestion prompt (PROMPT_OPENING in server/production/suggestions.py).
SUGGESTION_PROMPT_OPENING = "You are helping to set up a movie project."
# Heads the voices a voice suggestion chooses from, one "- <id>: ..." per line (VOICES_HEADING there).
VOICES_HEADING = "Voices to choose from (ID: name, description):"


class MockTextClient(MockClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (mock_model("mock-text", ModelType.TEXT),)
    OUTPUTS = tuple(json.dumps(script, indent=2) for script in _SCRIPTS)
    SUGGESTIONS = _SUGGESTIONS

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        if input_data.prompt.startswith(SUGGESTION_PROMPT_OPENING):
            voices = _listed_voices(input_data.prompt)
            return pick(voices or suggestions_for(input_data.prompt), seed)
        return super().generate(input_data, seed)


def suggestions_for(prompt: str) -> tuple[str, ...]:
    """What a suggestion prompt's field can be: the options of the ask it starts with, or every option for an ask
    that isn't listed."""
    ask = prompt.removeprefix(SUGGESTION_PROMPT_OPENING).strip().removeprefix("Suggest ")
    for start, options in _SUGGESTIONS.items():
        if ask.startswith(start):
            return options
    return tuple(option for options in _SUGGESTIONS.values() for option in options)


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
