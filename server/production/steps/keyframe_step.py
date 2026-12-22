"""Makes a still image of each shot from its description and reference images: a cheap check before video. Its
keyframe is the frame its video starts from; a shot whose video also ends on a given frame gets an end frame too
(end_frame_step.py), drawn the same way.

A shot can match an earlier shot of its scene: its keyframe is drawn with the earlier one's as a reference image, after
the bible's, so the place, the clothes and the light stay the same from shot to shot (its video gets it too). Matches
only point earlier, so a scene's keyframes are made in an order with no loops.

A shot that matches one can be cropped out of it instead (Shot.crop): the same moment from nearer, so its keyframe is
a piece of the earlier keyframe, enlarged, without calling the model (server/production/crops.py). The piece is where
the user draws it (KeyframeSettings), or else around the faces of the shot's characters, found on the earlier keyframe
by their reference images against those of the other characters in the earlier shot.
"""

from abc import abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import Field, model_validator

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType
from server.production import crops, speaker_faces
from server.production.models import Project, Record, Shot
from server.production.names import in_words
from server.production.steps import layered_keyframe
from server.production.steps.base_step import InputFile, Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    KEYFRAME,
    before_one_picture,
    bible_references,
    describe_keyframe,
    has_keyframe,
    left_out_references,
    matched_keyframe,
    picture_dependency,
    picture_input,
    reference_file_name,
    reference_targets,
)
from server.production.steps.staged import is_staged
from server.production.target import Target


class ShotPictureStep(Step):
    """A still of one of a shot's frames, drawn from its description and reference images: the keyframes sent first
    (first_pictures), the bible's images, then those sent after them if there's room (later_pictures)."""

    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "shot"
    EXTENSION = ".png"
    SENDS_REFERENCES = True

    @abstractmethod
    def pictures(self, ctx, shot: Shot) -> bool:
        """Whether the shot has this still."""

    @abstractmethod
    def describe(self, project: Project, shot: Shot, references: list[Target]) -> str:
        """The prompt for the still."""

    def first_pictures(self, ctx, shot: Shot) -> list[Target]:
        return []

    def later_pictures(self, ctx, shot: Shot) -> list[Target]:
        return []

    def targets(self, ctx):
        return [
            Target.for_shot(ctx.current_scene.number, shot.assigned_id)
            for shot in ctx.shots()
            if self.pictures(ctx, shot)
        ]

    def references(self, ctx, shot):
        if not self.pictures(ctx, shot):
            return []
        limit = ctx.model(self).max_reference_images
        first = self.first_pictures(ctx, shot)[:limit]
        bible = bible_references(ctx, self, shot, limit - len(first))
        later = self.later_pictures(ctx, shot)[: limit - len(first) - len(bible)]
        return first + bible + later

    def dependencies(self, ctx, target):
        dependencies = [("script", Target.for_scene(target.scene_number))]
        try:
            shot = ctx.shot(target)
        except StepError:
            return dependencies
        return dependencies + [picture_dependency(reference) for reference in self.references(ctx, shot)]

    def size(self, ctx, target) -> Size | None:
        # Its plan needs the reference images' takes, which only add to their count.
        shot = ctx.shot(target)
        references = self.references(ctx, shot)
        return Size(chars=len(self.describe(ctx.project, shot, references)), images=len(references))

    def plan(self, ctx, target):
        shot = ctx.shot(target)
        references = self.references(ctx, shot)
        files = {reference_file_name(reference): picture_input(ctx, reference) for reference in references}
        prompt = self.describe(ctx.project, shot, references)
        wanted = self.first_pictures(ctx, shot) + reference_targets(ctx.project, shot) + self.later_pictures(ctx, shot)
        return Plan(
            prompt=prompt,
            params={"aspect_ratio": aspect_ratio_for(ctx.model(self), ctx.project.aspect_ratio)},
            files=files,
            left_out=left_out_references(ctx, self, shot, wanted),
            hash_basis=before_one_picture(prompt),
        )

    def produce(self, ctx, target, plan):
        request = ImageInput(
            prompt=plan.prompt,
            reference_images=tuple(ctx.read_media(file.take) for file in plan.files.values()),
            aspect_ratio=plan.params["aspect_ratio"],
        )
        return StepOutput(ctx.client(self, plan).generate(request))


class CropBox(Record):
    """Where the user draws a cropped shot's keyframe on the keyframe it's cropped from: its left and top edges and its
    width, as fractions of that keyframe's width and height from its top left. Its height follows from the project's
    aspect ratio. It stays when that keyframe gets another take, which is cropped the same way."""

    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(ge=crops.MIN_CROP_WIDTH, le=1)

    @model_validator(mode="after")
    def _inside(self) -> "CropBox":
        if self.x + self.width > 1 + 1e-9:
            raise ValueError("The crop runs past the right edge of the keyframe")
        return self

    @property
    def box(self) -> crops.CropBox:
        return self.x, self.y, self.width


class KeyframeSettings(Record):
    # Where a cropped shot's keyframe is cut out, when the user draws it; else it's placed around the shot's
    # characters.
    crop: CropBox | None = None


class KeyframeStep(ShotPictureStep):
    NAME = KEYFRAME
    LABEL = "Keyframe"
    FRAME = "first"
    REQUIRES = ("script", "reference_image")
    SETTINGS = KeyframeSettings

    def pictures(self, ctx, shot):
        return has_keyframe(ctx, shot)

    def describe(self, project, shot, references):
        return describe_keyframe(project, shot, references)

    def later_pictures(self, ctx, shot):
        return matched_keyframe(ctx, shot)

    # A cropped shot: its keyframe is cut out of the matched shot's, and sends no model anything. A staged shot: it's
    # drawn in layers on its plate, each character with their own reference images (layered_keyframe.py), and
    # matches no other shot's keyframe, since the plate keeps the place.

    def references(self, ctx, shot):
        if crop_source(ctx, shot) is not None:
            return []
        if is_staged(ctx, shot):
            return layered_keyframe.character_references(ctx, self, shot)
        return super().references(ctx, shot)

    def dependencies(self, ctx, target):
        shot, source = _cropped(ctx, target)
        if shot is not None and source is None and is_staged(ctx, shot):
            return layered_keyframe.dependencies(ctx, self, target, shot)
        if shot is None or source is None:
            return super().dependencies(ctx, target)
        return [("script", Target.for_scene(target.scene_number)), picture_dependency(source)]

    def affected_by(self, ctx, target):
        # The reference images a crop is placed by aren't waited for (no model may take them, so the scene may not
        # make them), but another take of one places it again.
        shot, source = _cropped(ctx, target)
        dependencies = self.dependencies(ctx, target)
        if shot is None or source is None or _drawn(ctx, target) is not None:
            return dependencies
        return dependencies + [picture_dependency(each) for each in placed_by(ctx, shot)]

    def size(self, ctx, target):
        shot, source = _cropped(ctx, target)
        if source is not None:
            return None
        if shot is not None and is_staged(ctx, shot):
            return layered_keyframe.size(ctx, self, shot)
        return super().size(ctx, target)

    def plan(self, ctx, target):
        shot, source = _cropped(ctx, target)
        if shot is not None and source is None and is_staged(ctx, shot):
            return layered_keyframe.plan(ctx, self, target, shot)
        if shot is None or source is None:
            return super().plan(ctx, target)
        drawn = _drawn(ctx, target)
        placing = [] if drawn is not None else _placing(ctx, shot)
        return Plan(
            # The project's aspect ratio, which the piece is cut at, is what the take is changed at too.
            params={"crop": "found" if drawn is None else list(drawn.box), "aspect_ratio": ctx.project.aspect_ratio},
            files={
                "source": picture_input(ctx, source),
                **{reference_file_name(each.target): each for each in placing},
            },
            seeded=False,
        )

    def produce(self, ctx, target, plan):
        if "people" in plan.params:
            return StepOutput(layered_keyframe.draw(ctx, self, target, plan))
        if "crop" not in plan.params:
            return super().produce(ctx, target, plan)
        source = plan.files["source"]
        data = ctx.read_media(source.take)
        aspect = crops.aspect_value(plan.params["aspect_ratio"])
        drawn = plan.params["crop"]
        if drawn == "found":
            shot = ctx.shot(target)
            seen = _seen(ctx, shot, data, plan.files.values())
            if not seen.boxes:
                raise StepError(_not_found(ctx, shot, source.target))
            box = crops.frame(list(seen.boxes.values()), seen.width, seen.height, aspect)
        else:
            box = (drawn[0], drawn[1], drawn[2])
        return StepOutput(crops.crop_keyframe(data, box, aspect), source="cropped")

    def needs(self, ctx, target):
        shot, source = _cropped(ctx, target)
        if shot is None or source is None or _drawn(ctx, target) is not None:
            return None
        if not _characters(ctx.project, shot):
            return f"Draw the crop on {ctx.shot_name(source.shot_id)}'s keyframe: the shot has no one to frame"
        return None

    def check_settings(self, ctx, target, settings):
        assert isinstance(settings, KeyframeSettings)
        if settings.crop is None:
            return
        shot, source = _cropped(ctx, target)
        if shot is None or source is None:
            raise ValueError(f"{ctx.describe(target)} isn't cropped out of another shot's keyframe")
        if ctx.selected_take(KEYFRAME, source) is None:
            raise StepError(f"{ctx.shot_name(source.shot_id)} has no keyframe to crop from yet")


@dataclass(frozen=True)
class FoundCrop:
    """Where a cropped shot's keyframe is placed on the keyframe it's cropped from, when the user doesn't draw it, for
    them to check: the shot it's cropped from and its keyframe take in use; the box as fractions of that keyframe's
    width and height (left, top, width, height), or None with why it can't be placed."""

    source: str
    take: int | None
    box: tuple[float, float, float, float] | None
    message: str | None


def find_crop(ctx, target: Target) -> FoundCrop:
    """Where a cropped shot's keyframe is placed around its characters on the keyframe it's cropped from, as a run
    places it when the user hasn't drawn it. ValueError for a shot that isn't cropped."""
    shot, source = _cropped(ctx, target)
    if shot is None or source is None:
        raise ValueError(f"{ctx.describe(target)} isn't cropped out of another shot's keyframe")
    take = ctx.selected_take(KEYFRAME, source)

    def not_found(message: str) -> FoundCrop:
        return FoundCrop(source.shot_id, None if take is None else take.number, None, message)

    if take is None:
        return not_found(f"{ctx.shot_name(source.shot_id)} has no keyframe yet")
    if not _characters(ctx.project, shot):
        return not_found("The shot has no one to frame; draw the crop")
    placing = _placing(ctx, shot)
    seen = _seen(ctx, shot, ctx.read_media(take), placing)
    if not seen.boxes:
        return not_found(_not_found(ctx, shot, source))
    width, height = seen.width, seen.height
    aspect = crops.aspect_value(ctx.project.aspect_ratio)
    box = crops.frame(list(seen.boxes.values()), width, height, aspect)
    left, top, right, bottom = crops.pixel_box(box, width, height, aspect)
    fractions = (left / width, top / height, (right - left) / width, (bottom - top) / height)
    return FoundCrop(source.shot_id, take.number, fractions, None)


def crop_source(ctx, shot: Shot) -> Target | None:
    """The keyframe a shot's keyframe is cropped out of: the matched shot's, for a shot with crop; None for one
    drawn."""
    if not shot.crop:
        return None
    return next(iter(matched_keyframe(ctx, shot)), None)


def placed_by(ctx, shot: Shot) -> list[Target]:
    """The reference images a cropped shot's keyframe is placed by, when the user doesn't draw it: those of the shot's
    characters, then those of the other characters in the shot it's cropped from, who mustn't be taken for them."""
    source = crop_source(ctx, shot)
    matched = next((each for each in ctx.shots() if source is not None and each.id == source.shot), None)
    targets = [each for each in reference_targets(ctx.project, shot) if each.asset_kind == "character"]
    if matched is not None:
        targets += [each for each in reference_targets(ctx.project, matched)
                    if each.asset_kind == "character" and each.asset_id not in shot.characters]
    return list(dict.fromkeys(targets))


def _placing(ctx, shot: Shot) -> list[InputFile]:
    """The takes in use of the reference images a cropped shot's keyframe is placed by (placed_by), of those made."""
    takes = ((each, ctx.selected_take("reference_image", each)) for each in placed_by(ctx, shot))
    return [InputFile("reference_image", each, take) for each, take in takes if take is not None and take.media_key]


def _cropped(ctx, target: Target) -> tuple[Shot | None, Target | None]:
    """The target's shot, and the keyframe it's cropped out of (None for a shot drawn); (None, None) for a shot no
    longer in the script."""
    try:
        shot = ctx.shot(target)
    except StepError:
        return None, None
    return shot, crop_source(ctx, shot)


def _drawn(ctx, target: Target) -> CropBox | None:
    return KeyframeSettings.model_validate(ctx.slot(KEYFRAME, target).settings).crop


def _characters(project: Project, shot: Shot) -> list[str]:
    """The shot's characters that are in the project, to frame a crop around."""
    return [each for each in shot.characters if project.character(each) is not None]


def _seen(ctx, shot: Shot, source: bytes, files: Iterable[InputFile]) -> speaker_faces.Seen:
    """Where the shot's characters are on the keyframe it's cropped from, by the reference images among files."""
    by_character: dict[str, list[bytes]] = {}
    for file in files:
        if file.step == "reference_image":
            by_character.setdefault(file.target.asset_ref[1], []).append(ctx.read_media(file.take))
    looked_for = {each: by_character.pop(each) for each in _characters(ctx.project, shot) if each in by_character}
    return speaker_faces.find_characters(source, looked_for, list(by_character.values()))


def _not_found(ctx, shot: Shot, source: Target) -> str:
    names = [entry.name for each in _characters(ctx.project, shot) if (entry := ctx.project.character(each))]
    who = in_words(names)
    verb = "wasn't" if len(names) == 1 else "weren't"
    return f"{who} {verb} found on {ctx.shot_name(source.shot_id)}'s keyframe; draw the crop on it"
