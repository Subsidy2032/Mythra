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
                "delivery": "quiet, resolved",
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
                "delivery": "barely above a whisper",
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


# The starts of set and staging prompts, and the headings of the JSON a staging prompt gives (server/production/steps/
# set_step.py and staging_step.py), and of one that asks for part of a staging again (restaging.py).
SET_PROMPT_OPENING = "You're building a simple 3D model of a place for a film, its set"
STAGING_PROMPT_OPENING = "You're staging a scene of a film in a simple 3D model of its location, its set"
SET_HEADING = "The set, as JSON:"
SHOTS_HEADING = "The shots to stage, as JSON:"
STAGED_HEADING = "The scene is staged already, as JSON:"
PLACE_HEADING = "Who and what to place, as JSON:"
# The set the mock builds of any place: a plain room with a table and two benches in the middle, a counter along the
# left wall and a door at the back.
_SET = {
    "room": {"width": 6.0, "depth": 8.0, "height": 3.0},
    "surfaces": {"walls": "#7a6a58", "ceiling": "#4a4440", "floor": "#55504a"},
    "shapes": [
        {"name": "wooden table", "kind": "box", "size": [0.8, 1.4, 0.05], "center": [3.0, 5.0, 0.73],
         "colour": "#6b4528"},
        {"name": "table leg", "kind": "cylinder", "size": [0.12, 0.12, 0.7], "center": [3.0, 5.0, 0.35],
         "colour": "#4a2f1c"},
        {"name": "bench, left", "kind": "box", "size": [0.45, 1.4, 0.45], "center": [2.2, 5.0, 0.225],
         "colour": "#8e2a24"},
        {"name": "bench, right", "kind": "box", "size": [0.45, 1.4, 0.45], "center": [3.8, 5.0, 0.225],
         "colour": "#8e2a24"},
        {"name": "long counter", "kind": "box", "size": [0.6, 5.0, 1.05], "center": [0.6, 4.0, 0.525],
         "colour": "#5f3a1e"},
        {"name": "back door", "kind": "box", "size": [1.0, 0.08, 2.1], "center": [4.8, 7.96, 1.05],
         "colour": "#5c6670"},
        {"name": "lamp", "kind": "cylinder", "size": [0.3, 0.3, 0.3], "center": [3.0, 5.0, 2.6],
         "colour": "#f0c060", "glow": True},
    ],
    "signs": [],
    "cameras": [{"image": "main", "position": [3.0, 0.3, 1.6], "look_at": [3.0, 6.0, 1.0], "vertical_fov": 45}],
    "look": "a plain room with worn wooden furniture in warm light",
}


class MockTextClient(MockClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (mock_model("mock-text", ModelType.TEXT, max_reference_images=4),)
    OUTPUTS = tuple(json.dumps(script, indent=2) for script in _SCRIPTS)
    SUGGESTIONS = _SUGGESTIONS

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        if input_data.prompt.startswith(SUGGESTION_PROMPT_OPENING):
            voices = _listed_voices(input_data.prompt)
            return pick(voices or suggestions_for(input_data.prompt), seed)
        if input_data.prompt.startswith(SET_PROMPT_OPENING):
            return json.dumps(_SET, indent=2)
        if input_data.prompt.startswith(STAGING_PROMPT_OPENING):
            return json.dumps(staging_for(input_data.prompt), indent=2)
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


def staging_for(prompt: str) -> dict:
    """A staging of the shots a staging prompt gives, in the set it gives: everyone standing in a row across the room,
    facing the entrance, one extra at the back, and each shot's camera by the entrance, looking at its first
    character. Asked for part of a staging there is, it writes that part alone: whoever it's to place in such a row
    with those who are placed already, extras and props where they were, and the shots with the cameras they have. Asked
    for the extras anew, which are then not among who it's to place, it writes those there were."""
    if STAGED_HEADING in prompt:
        return _part_of_staging(prompt)
    set_json = _json_after(prompt, SET_HEADING)
    shots = json.loads(prompt.split(SHOTS_HEADING, 1)[1].split("\n\nWrite:", 1)[0])
    location = prompt.split("(ID ", 1)[1].split(")", 1)[0].strip("'\"")
    width, depth = set_json["room"]["width"], set_json["room"]["depth"]
    characters = list(dict.fromkeys(character for shot in shots for character in shot["characters"]))
    row = depth * 0.35
    spots = _in_a_row(characters, set_json["room"])
    return {
        "location": location,
        "cast": [_standing(character, spot) for character, spot in spots.items()],
        "extras": [{"name": "passer-by", "position": [round(width * 0.8, 2), round(depth * 0.8, 2)], "facing": 270,
                    "pose": "standing"}],
        "props": [],
        "shots": {
            shot["id"]: _staged_shot(shot, spots.get(next(iter(shot["characters"]), ""), [width / 2, row]), width)
            for shot in shots
        },
    }


def _part_of_staging(prompt: str) -> dict:
    """The part of a staging that a prompt asks for again (see staging_for)."""
    room, staged = _json_after(prompt, SET_HEADING)["room"], _json_after(prompt, STAGED_HEADING)
    wanted = _json_after(prompt, PLACE_HEADING)
    shots = json.loads(prompt.split(SHOTS_HEADING, 1)[1].split("\n\nWrite:", 1)[0])
    placed = {person["character"]: person["position"] for person in staged["cast"]}
    spots = _in_a_row(list(dict.fromkeys([*placed, *wanted["cast"]])), room)
    spots = placed | {character: spots[character] for character in wanted["cast"]}
    made = {}
    for shot in shots:
        looks_at = spots.get(next(iter(shot["characters"]), ""), [room["width"] / 2, room["depth"] * 0.35])
        made[shot["id"]] = _staged_shot(shot, looks_at, room["width"])
        if shot["id"] in staged["shots"]:
            made[shot["id"]]["camera"] = staged["shots"][shot["id"]]["camera"]
    return {
        "location": staged["location"],
        "cast": [_standing(character, spots[character]) for character in wanted["cast"]],
        "extras": [extra for extra in staged["extras"] if extra["name"] in wanted.get("extras", [extra["name"]])],
        "props": [prop for prop in staged["props"] if prop["prop"] in wanted["props"]],
        "shots": made,
    }


def _json_after(prompt: str, heading: str):
    """The JSON a prompt gives on the line after a heading."""
    return json.loads(prompt.split(heading, 1)[1].strip().split("\n", 1)[0])


def _in_a_row(characters: list[str], room: dict) -> dict[str, list[float]]:
    """A spot for each character, by ID, in a row across a set's room."""
    return {character: [round(room["width"] * (place + 1) / (len(characters) + 1), 2), room["depth"] * 0.35]
            for place, character in enumerate(characters)}


def _standing(character: str, spot: list[float]) -> dict:
    return {"character": character, "position": spot, "facing": 180, "pose": "standing"}


def _staged_shot(shot: dict, looks_at: list[float], width: float) -> dict:
    """A shot of a staging: its camera by the entrance, looking at a spot, and what everyone in it is doing."""
    return {
        "camera": {"position": [round(width / 2, 2), 0.2, 1.5], "look_at": [*looks_at, 1.4], "vertical_fov": 50},
        "doing": {character: "They stand still, looking towards the left of the picture."
                  for character in shot["characters"]},
        "extras": "Someone passing through.",
    }
