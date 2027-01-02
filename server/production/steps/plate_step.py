"""Makes a staged shot's plate: the empty place from the shot's camera, a photograph the image model makes of the set's
view from there (server/production/render.py), with no people in it. The shot's keyframe is drawn on it in layers.

The image model keeps the camera of any other picture of the place it's sent, so the look (materials, wear, light)
comes from a picture taken at least 45 degrees round from the shot's camera: one of the location's reference images
(where the set says its camera stood), or an earlier shot's plate; without one, the plate is drawn from the view and
words alone. In a test, a plate lined up with its view to within a few pixels.
"""

import cv2
import numpy as np

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production import layers, render
from server.production.models import Shot
from server.production.staging import Camera, PlacedProp, Set, Staging, look_picture
from server.production.steps.base_step import Fit, InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.staged import (
    PLATE,
    SET,
    STAGING,
    location_images,
    read_set,
    read_staging,
    set_take,
    set_target,
    shots_at,
    sign_files,
    sign_pictures,
    staged_shots,
    staging_of_shot,
    unseen_change,
)
from server.production.target import Target

# The width a view is drawn at, its height following from the aspect ratio: GPT Image's 1536 by 864 at 16:9.
VIEW_WIDTH = 1536
# The longest side of the look picture sent with a view.
LOOK_SIZE = 1024
# How many of the plain shapes the prompt names, nearest first.
NAMED_SHAPES = 14


class PlateStep(Step):
    NAME = PLATE
    LABEL = "Plate"
    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "shot"
    EXTENSION = ".png"
    REQUIRES = (STAGING,)

    def targets(self, ctx):
        return [Target.for_shot(ctx.current_scene.number, shot.assigned_id) for shot in staged_shots(ctx)]

    def dependencies(self, ctx, target):
        dependencies = [("script", Target.for_scene(target.scene_number))]
        try:
            shot = ctx.shot(target)
            if shot.location is not None:
                dependencies.append((STAGING, Target.for_place(target.scene_number, shot.location)))
            staging = read_staging(staging_of_shot(ctx, shot))
            set_ = read_set(set_take(ctx, staging.location))
        except StepError:
            return dependencies
        dependencies.append((SET, set_target(staging.location)))
        look = self._look(ctx, target, staging, set_)
        if look is not None:
            dependencies.append(look)
        return dependencies

    def _look(self, ctx, target: Target, staging: Staging, set_: Set) -> tuple[str, Target] | None:
        """The picture a shot's plate takes its look from (see look_picture): of the location's reference images
        whose camera the set knows, then the plates of earlier shots staged there, the first taken from far enough
        round."""
        shot_staging = staging.shots.get(target.shot_id)
        if shot_staging is None:
            return None
        candidates: list[tuple[tuple[str, Target], Camera]] = [
            (("reference_image", image_target), camera)
            for image, image_target in location_images(ctx, staging.location)
            if (camera := set_.camera_of(image)) is not None
        ]
        for shot in shots_at(ctx, ctx.shots(), staging.location):
            if shot.id == target.shot:
                break
            if shot.assigned_id in staging.shots:
                candidates.append(((PLATE, Target.for_shot(target.scene_number, shot.assigned_id)),
                                   staging.shots[shot.assigned_id].camera))
        return look_picture(shot_staging.camera, candidates)

    def size(self, ctx, target):
        staging = read_staging(staging_of_shot(ctx, ctx.shot(target)))
        set_ = read_set(set_take(ctx, staging.location))
        look = self._look(ctx, target, staging, set_)
        return Size(chars=len(PLATE_PROMPT) + 400, images=1 + (look is not None))

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        staging = read_staging(staging_of_shot(ctx, shot))
        shot_staging = staging.shots.get(shot.assigned_id)
        if shot_staging is None:
            raise StepError(f"The staging has no camera for {ctx.shot_name(shot.assigned_id)}")
        location = ctx.project.location(staging.location)
        if location is None:
            raise StepError(f"The staging's location {staging.location!r} isn't in the bible")
        set_file = set_take(ctx, staging.location)
        set_ = read_set(set_file)
        aspect_ratio = aspect_ratio_for(ctx.model(self), ctx.project.aspect_ratio)
        files = {"set": InputFile(SET, set_target(staging.location), set_file),
                 **sign_files(ctx, staging.location, set_)}
        look = self._look(ctx, target, staging, set_)
        if look is not None:
            files["look"] = InputFile(look[0], look[1], ctx.selected_media(*look).take)
        prompt = plate_prompt(set_.look or location.description, _shapes(set_, staging, shot, aspect_ratio),
                              look is not None, ctx.project.style)
        return Plan(
            prompt=prompt,
            # What it's drawn from: the set (a file) and the shot's camera and placed props, not where the people are,
            # so moving someone leaves the plate as it is.
            params={"aspect_ratio": aspect_ratio, "camera": shot_staging.camera.model_dump(mode="json"),
                    "props": [prop.model_dump(mode="json") for prop in staging.props]},
            files=files,
        )

    def fit(self, ctx, target, take, plan):
        return Fit(kept=unseen_change(ctx, take, plan))

    def produce(self, ctx, target, plan):
        set_ = read_set(plan.files["set"].take)
        camera = Camera.model_validate(plan.params["camera"])
        props = [PlacedProp.model_validate(prop) for prop in plan.params["props"]]
        width, height = view_size(plan.params["aspect_ratio"])
        view = layers.empty_view(set_, camera, props, sign_pictures(ctx, set_, plan.files), width, height)
        images = [layers.encode(view)]
        if "look" in plan.files:
            images.append(layers.encode(layers.decode(ctx.read_media(plan.files["look"].take)), LOOK_SIZE))
        answer = ctx.client(self, plan).generate(
            ImageInput(prompt=plan.prompt, reference_images=tuple(images), aspect_ratio=plan.params["aspect_ratio"])
        )
        return StepOutput(fitted(answer, width, height))


def view_size(aspect_ratio: str) -> tuple[int, int]:
    """The size a view is drawn at for an aspect ratio such as "16:9"."""
    across, down = (int(part) for part in aspect_ratio.split(":"))
    if across >= down:
        return VIEW_WIDTH, round(VIEW_WIDTH * down / across)
    return round(VIEW_WIDTH * across / down), VIEW_WIDTH


def fitted(answer: bytes, width: int, height: int) -> bytes:
    """The model's picture at the view's size, so the people's figures, drawn at that size, fit it."""
    try:
        picture = layers.decode(answer)
    except ValueError as error:
        raise StepError("The image model's answer isn't an image that can be read") from error
    if picture.shape[:2] != (height, width):
        picture = cv2.resize(picture, (width, height), interpolation=cv2.INTER_AREA)
    return layers.encode(picture)


def _shapes(set_: Set, staging: Staging, shot: Shot, aspect_ratio: str) -> list[str]:
    """The names of the plain shapes the shot's camera sees, nearest first, each once."""
    camera = staging.shots[shot.assigned_id].camera
    width, height = view_size(aspect_ratio)
    shapes = [(shape.name, shape.center) for shape in set_.shapes]
    props = {prop.prop: prop for prop in staging.props}
    shapes += [(prop_id, prop.center) for prop_id, prop in props.items()]
    if not shapes:
        return []
    centres = np.array([centre for _, centre in shapes], float)
    seen = render.in_view(camera, width / height, centres)
    distance = np.linalg.norm(centres - np.array(camera.position), axis=1)
    names = [shapes[index][0] for index in np.argsort(distance) if seen[index]]
    return list(dict.fromkeys(names))[:NAMED_SHAPES]


PLATE_PROMPT = """Image 1 is a simple 3D model of a place. Turn it into a real photograph of that place from exactly \
the same camera. Every bench, table, stool, counter, door, sign and picture frame stays exactly where it is in image \
1, with the same size and shape, and the framing doesn't move or zoom: laid over image 1, every edge of the furniture \
lines up."""


def plate_prompt(look: str, shapes: list[str], with_look: bool, style: str) -> str:
    lines = [PLATE_PROMPT, f"It is {look.rstrip('.')}."]
    if shapes:
        lines.append(f"The plain shapes are, nearest first: {'; '.join(shapes)}.")
    lines.append("Keep the signs on the walls as they are in image 1. The place is empty: there are no people.")
    if with_look:
        lines.append("Image 2 shows another corner of the same place, from a different camera. Take only its look "
                     "from it: the materials, the wear, the colours and the light. Don't copy its camera or where "
                     "things are in it.")
    if style:
        lines.append(f"Style: {style}")
    lines.append("A 35mm film still, with subtle grain. One single picture that fills the whole frame.")
    return "\n".join(lines)
