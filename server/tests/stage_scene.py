"""One staged scene (stage_scene.json) that the server's renderer and the browser's drawing are both held to, so a
staging looks the same in a plate's view and on the page. The file has the scene (inputs), and worked out from it:

- parts: what the API says there is to draw of it (parts.of_staging).
- views: what render.py draws of it from four cameras. points: where places in the room fall in the picture, in pixels
  from its top left. rays: what single pixels see (a set's part or a person by name, or the room), how far along the
  ray, which way the surface faces there, and the colour drawn; for a picture on a wall, also which spot of its image,
  as fractions from the image's top left. Only pixels well within one surface are taken. mean: the whole picture's
  mean colour, which the edge lines count in too.

test_stage_parts.py checks both here, and client/src/lib/stage-scene.test.ts what the browser draws. When what things
look like is meant to change, or the scene itself, print the file again and put it in its place (it's printed, since
the containers can only read this folder), and look at what changed in it:

    docker compose -f compose.yaml -f compose.dev.yaml run --rm --no-deps -T worker \
      python -m server.tests.stage_scene > scene.json && mv scene.json server/tests/stage_scene.json
"""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from pydantic_core import to_jsonable_python

from server.production import render
from server.production.models import Project
from server.production.parts import StagingParts, WallPicture, of_set, of_staging
from server.production.staging import Camera, Placement, Set, Staging

SCENE = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
PROJECT = Project.model_validate(SCENE["inputs"]["project"])
SET = Set.model_validate(SCENE["inputs"]["set"])
STAGING = Staging.model_validate(SCENE["inputs"]["staging"])
WIDTH, HEIGHT = 320, 180
# Every so many pixels is a ray, when the pixels this far around it are on the same surface: near an edge, what a
# pixel sees turns on the last decimals, and the two sides draw their edge lines differently. People have no lines, and
# their limbs are thin, so theirs are closer together.
EVERY, AROUND = 20, 3
EVERY_ON_A_PERSON, AROUND_ON_A_PERSON = 8, 1


def reference_image() -> np.ndarray:
    """What every reference image of the scene's place looks like: a gradient, redder to the right and greener
    downwards, so a colour on a wall says which spot of the image is there."""
    across, down = np.meshgrid(np.arange(256), np.arange(256))
    return np.stack([across, down, np.full_like(across, 255)], axis=2).astype(np.uint8)


def staging_parts() -> StagingParts:
    inputs = SCENE["inputs"]
    return of_staging(PROJECT, SET, STAGING, inputs["characters"], inputs["images"], inputs["take"])


def view(name: str, shot: str, camera: Camera) -> dict[str, Any]:
    """What render.py draws of the scene from a camera, with everyone who's in the shot."""
    lens = render.Lens.through(camera, WIDTH, HEIGHT)
    image = reference_image()
    signs = {}
    for sign in SET.signs:
        left, top, width, height = (round(each * 256) for each in sign.crop)
        signs[sign.name] = image[top:top + height, left:left + width]
    set_parts = render.set_parts(SET, signs, STAGING.props)
    _, parts = of_set(SET, STAGING.props, {prop.id: prop.name for prop in PROJECT.props})
    names = {surface.id: called for surface, called in zip(set_parts, ["room", *(part.name for part in parts)],
                                                           strict=True)}
    pictures = {part.name for part in parts if isinstance(part, WallPicture)}
    placements: dict[str | None, Placement] = {**STAGING.placed(shot)}
    extras = {extra.name: extra for extra in STAGING.extras}
    figures = []
    for owner, person in enumerate(staging_parts().shots[shot], start=1):
        placement = extras[person.name] if person.character is None else placements[person.character]
        figure = render.figure_parts(render.Figure(person.name, placement, person.colour), owner)
        names |= {surface.id: person.name for surface in figure}
        figures += figure
    frame = render.cast([*set_parts, *figures], lens)
    drawn = render.picture(frame)

    room = SET.room
    places = [(x, y, z) for x in (0, room.width) for y in (0, room.depth) for z in (0, room.height)]
    places += [shape.center for shape in SET.shapes]
    spots, ahead = lens.project(np.array(places, float))
    return {
        "name": name,
        "shot": shot,
        "camera": camera.model_dump(mode="json"),
        "width": WIDTH,
        "height": HEIGHT,
        "points": [{"at": list(map(float, place)), "falls": _rounded(spot)}
                   for place, spot, seen in zip(places, spots, ahead, strict=True) if seen],
        "rays": [_ray(frame, drawn, names, pictures, column, row)
                 for row in range(AROUND, HEIGHT - AROUND) for column in range(AROUND, WIDTH - AROUND)
                 if _is_ray(frame, column, row)],
        "mean": _rounded(drawn.reshape(-1, 3).mean(axis=0)),
    }


def _is_ray(frame: render.Frame, column: int, row: int) -> bool:
    """Whether a pixel is one of the rays: at its place in the grid, with those around it all on the part it's on and
    none across a corner of it."""
    person = frame.owner[row, column] > render.SET
    every, reach = (EVERY_ON_A_PERSON, AROUND_ON_A_PERSON) if person else (EVERY, AROUND)
    if column % every != every // 2 or row % every != every // 2 or not frame.hit[row, column]:
        return False
    around = (slice(row - reach, row + reach + 1), slice(column - reach, column + reach + 1))
    turned = frame.normal[around] @ frame.normal[row, column] < 0.9
    return bool((frame.part[around] == frame.part[row, column]).all() and (person or not turned.any()))


def _ray(frame: render.Frame, drawn: np.ndarray, names: dict[int, str], pictures: set[str], column: int,
         row: int) -> dict[str, Any]:
    ray = {
        "pixel": [column, row],
        "sees": names[int(frame.part[row, column])],
        "distance": _rounded(frame.distance[row, column]),
        "normal": _rounded(frame.normal[row, column]),
        "drawn": drawn[row, column].tolist(),
    }
    if ray["sees"] in pictures:
        # The image is as blue as can be everywhere, so what's left of its blue is how bright it's shown.
        red, green, blue = (float(each) for each in frame.albedo[row, column])
        ray["spot"] = _rounded([(red / blue * 255 + 0.5) / 256, (green / blue * 255 + 0.5) / 256])
    return ray


def _rounded(values: Any) -> Any:
    """Numbers to 6 decimals, without a zero's sign."""
    return (np.round(np.asarray(values, float), 6) + 0.0).tolist()


def current() -> dict[str, Any]:
    """The file as today's code has it: its scene, and the parts and views worked out from it again."""
    inputs = SCENE["inputs"]
    views = [view(name, name, shot.camera) for name, shot in STAGING.shots.items()]
    views += [view(each["name"], each["shot"], Camera.model_validate(each["camera"])) for each in inputs["other_views"]]
    return {"inputs": inputs, "parts": to_jsonable_python(staging_parts()), "views": views}


def written(value: Any, indent: str = "") -> str:
    """JSON with whatever fits on a line of 160 characters on one, so a ray takes a line."""
    line = json.dumps(value, ensure_ascii=False)
    if len(indent) + len(line) < 160 or not isinstance(value, dict | list):
        return line
    inner = indent + "  "
    if isinstance(value, dict):
        items = [f"{inner}{json.dumps(key)}: {written(each, inner)}" for key, each in value.items()]
    else:
        items = [inner + written(each, inner) for each in value]
    opening, closing = "{}" if isinstance(value, dict) else "[]"
    return f"{opening}\n" + ",\n".join(items) + f"\n{indent}{closing}"


if __name__ == "__main__":
    sys.stdout.write(written(current()) + "\n")
