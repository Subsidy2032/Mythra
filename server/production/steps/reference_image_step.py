"""Makes a reference image for a character, location or prop in the bible, so they look the same in every shot:
its main image, or an extra one showing what the extra image's label says (a side view, an open box), drawn from its
own description in place of the entry's when it has one. A character's extra image is drawn with its main image, where
the image model takes one, so it's the same person: it waits for the main image, and a new take of that puts it out
of date.

Must-match props (a real product) are never generated: their reference images have to be uploaded.
"""

from dataclasses import replace
from typing import TYPE_CHECKING, TypeGuard

from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import Model, ModelType
from server.production.models import AssetKind, Prop, Shot
from server.production.steps.base_step import Plan, Step, StepError, StepOutput
from server.production.steps.formats import aspect_ratio_for
from server.production.steps.shot_prompt import (
    before_one_picture,
    has_end_frame,
    keyframe_target,
    matched_keyframe,
    one_picture,
    reference_targets,
)
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext


def picture_steps(ctx: "StepContext") -> list[Step]:
    """The steps of the project's workflow that send a shot's reference images to their models."""
    return [step for step in ctx.workflow.steps if step.SENDS_REFERENCES]


class ReferenceImageStep(Step):
    NAME = "reference_image"
    LABEL = "Reference images"
    MODEL_TYPE = ModelType.IMAGE
    SCOPE = "asset"
    EXTENSION = ".png"
    REQUIRES = ("script",)

    def targets(self, ctx):
        """The reference images the scene's outputs wait for, each listed once, shot by shot: those its keyframes, end
        frames and videos send (one that no model takes isn't made), then those its other outputs are made from (lip
        sync's, for finding the speaker, past what the models take), then those the bible's other outputs it waits for
        are made from (the sets of the places it's staged at, whose shots don't send their images). A scene run doesn't
        make them (they're the project's, made by their own jobs), but lists them, so the scene shows what it waits for,
        and so they can be made."""
        others = {
            step: set(step.targets(ctx))
            for step in ctx.workflow.steps
            if step.SCOPE == "shot" and not step.SENDS_REFERENCES and step.NAME != self.NAME
        }
        targets = []

        def add(found: list[Target]):
            for target in found:
                # A character's extra image drawn with the main image waits for it, so the main image is listed too.
                for each in [main, target] if (main := self._drawn_with(ctx, target)) is not None else [target]:
                    if each not in targets:
                        targets.append(each)

        for shot in ctx.shots():
            found = [target for target, steps in shot_references(ctx, shot) if steps]
            at = Target.for_shot(ctx.current_scene.number, shot.assigned_id)
            for step, made in others.items():
                if at in made:
                    found += [target for name, target in step.dependencies(ctx, at) if name == self.NAME]
            add(found)
        for step in ctx.workflow.steps:
            if step.SCOPE == "asset" and step.NAME != self.NAME:
                add([target for made in step.targets(ctx)
                     for name, target in step.dependencies(ctx, made) if name == self.NAME])
        return targets

    def _drawn_with(self, ctx: "StepContext", target: Target) -> Target | None:
        """The main image a character's extra image is drawn with, where the image model takes an image; None for any
        other reference image, drawn from words alone. A place isn't: its main image would pull another view of it
        back to its own, and a prop's other images are often of it otherwise (opened, in use)."""
        kind, asset_id = target.asset_ref
        if target.image is None or kind != "character" or ctx.model(self).max_reference_images < 1:
            return None
        return Target.for_asset(kind, asset_id)

    def dependencies(self, ctx, target):
        main = self._drawn_with(ctx, target)
        return [] if main is None else [(self.NAME, main)]

    def needs(self, ctx, target):
        # A must-match prop's image is uploaded, never made, so until there's one in use the shots that show it wait.
        entry = ctx.project.asset(*target.asset_ref)
        if must_match(entry) and ctx.selected_take(self.NAME, target) is None:
            return must_match_message(entry.name)
        return None

    def size(self, ctx, target):
        # A must-match prop's image is uploaded, never made.
        if must_match(ctx.project.asset(*target.asset_ref)):
            return None
        # One drawn with the main image needs its take, which only adds an image.
        if self._drawn_with(ctx, target) is not None:
            return Size(chars=len(self._request(ctx, target).prompt), images=1)
        return super().size(ctx, target)

    def _request(self, ctx: "StepContext", target: Target) -> ImageInput:
        """The request for the target, without the main image it's drawn with, if it is."""
        project = ctx.project
        kind, asset_id = target.asset_ref
        entry = project.asset(kind, asset_id)
        if entry is None:
            raise StepError(f"No {kind} {asset_id!r} in the bible")
        label = image_description = ""
        if target.image is not None:
            image = entry.extra_image(target.image)
            if image is None:
                raise StepError(f"{entry.name} has no image {target.image!r}")
            label, image_description = image.label, image.description
        request = reference_request(
            ctx.model(self), kind, entry.name, entry.description, project.style, project.aspect_ratio,
            label=label, image_description=image_description,
        )
        if self._drawn_with(ctx, target) is None:
            return request
        return replace(request, prompt=drawn_with_main(entry.name, bool(image_description)) + request.prompt)

    def plan(self, ctx, target):
        request = self._request(ctx, target)
        main = self._drawn_with(ctx, target)
        # A run waits for the main image (dependencies), so every take made has it; a photo can be uploaded before.
        files = {} if main is None or ctx.selected_take(self.NAME, main) is None else {
            "main": ctx.selected_media(self.NAME, main)
        }
        entry = ctx.project.asset(*target.asset_ref)
        # An uploaded image of a real object stays right when its description changes.
        hash_basis = {"must_match": True} if must_match(entry) else before_one_picture(request.prompt)
        return Plan(prompt=request.prompt, params={"aspect_ratio": request.aspect_ratio}, files=files,
                    hash_basis=hash_basis)

    def older_plans(self, ctx, target, plan):
        # Until 2027-01-01, a character's or prop's request ended on the project's style too. Until 2026-12-23, a
        # request didn't end by saying its description comes first, and a character's extra image was drawn from words
        # alone; and one uploaded before its main image had a take was made without it. Takes made from those stay as
        # they are until what they show changes.
        basis = plan.hash_basis
        if not isinstance(basis, str):
            return []
        before, drawn_as, words = basis.rpartition(DRAWN_AS)
        plain = without_description_first(words)
        styled, unended = [], [] if plain is None else [plain]
        if plain is not None and ctx.project.style and target.asset_ref[0] not in STYLED_KINDS:
            with_style = f"{plain} Style: {ctx.project.style}"
            styled.append(with_style + DESCRIPTION_FIRST_STYLED)
            unended.append(with_style)
        if not drawn_as:
            return [replace(plan, hash_basis=each) for each in [*styled, *unended]]
        with_main = [before + drawn_as + each for each in styled]
        return [
            *(replace(plan, hash_basis=each) for each in with_main),
            # Made without the main image, or drawn from its words alone (by a model that takes no image).
            *(replace(plan, files={}, hash_basis=each) for each in [basis, *with_main, words, *styled, *unended]),
        ]

    def produce(self, ctx, target, plan):
        entry = ctx.project.asset(*target.asset_ref)
        if must_match(entry):
            raise StepError(must_match_message(entry.name))
        images = tuple(ctx.read_media(file.take) for file in plan.files.values())
        request = ImageInput(prompt=plan.prompt, reference_images=images, aspect_ratio=plan.params["aspect_ratio"])
        return StepOutput(ctx.client(self, plan).generate(request))


def shot_references(ctx: "StepContext", shot: Shot, *, keyframes: bool = False) -> list[tuple[Target, list[str]]]:
    """Every reference image of what the shot shows, most important first, with the names of the steps whose models
    take it (none when there are more than they take, or none picture the shot). With keyframes, the keyframes its
    stills are drawn with come after them (see Step.references): the shot's own, for its end frame, and the matched
    shot's."""
    sent = {step.NAME: step.references(ctx, shot) for step in picture_steps(ctx)}
    targets = reference_targets(ctx.project, shot)
    if keyframes:
        own = [keyframe_target(ctx, shot.id)] if has_end_frame(ctx, shot) else []
        targets = targets + own + matched_keyframe(ctx, shot)
    return [(target, [name for name, references in sent.items() if target in references]) for target in targets]


def reference_request(
    model: Model,
    kind: AssetKind,
    name: str,
    description: str,
    style: str,
    project_aspect_ratio: str,
    *,
    label: str = "",
    image_description: str = "",
) -> ImageInput:
    """The request for a reference image, an extra one showing label, and with image_description, drawn as that in
    place of the entry's description; also used for suggested images (server/production/suggestions.py). Only a
    location's is told the project's style (STYLED_KINDS)."""
    subject = name
    if image_description:
        subject, description = (f"{name}, {label}" if label else name), image_description
    elif label:
        # The main image's prompt, and an undescribed extra image's, are unchanged from before, so their takes don't go
        # stale.
        description = f"{description}. Showing: {label}"
    if kind == "character":
        prompt = f"Character reference of {subject}: {description}. Full body, neutral pose, plain background."
        # Square suits a character or object reference; otherwise fall back to the project's shape.
        aspect_ratio = aspect_ratio_for(model, "1:1", project_aspect_ratio)
    elif kind == "prop":
        prompt = f"Reference image of {subject}: {description}. The object alone on a plain background."
        aspect_ratio = aspect_ratio_for(model, "1:1", project_aspect_ratio)
    else:
        prompt = f"Reference image of {subject}: {description}. No people."
        aspect_ratio = aspect_ratio_for(model, project_aspect_ratio)
    styled = bool(style) and kind in STYLED_KINDS
    if styled:
        prompt += f" Style: {style}"
    return ImageInput(prompt=one_picture(prompt + (DESCRIPTION_FIRST_STYLED if styled else DESCRIPTION_FIRST)),
                      aspect_ratio=aspect_ratio)


# The kinds of entries whose reference images are drawn in the project's style. A character or prop isn't: image models
# follow the style over whatever the description says, and the shots they're in are drawn in it anyway.
STYLED_KINDS: tuple[AssetKind, ...] = ("location",)

# What a reference image's request ends on (before asking for one picture): that what its description asks of the
# picture (a white background, a pose) wins over the request's own words and a location's style, which the image
# model otherwise follows. A request made before 2026-12-23 ended without it (see without_description_first).
DESCRIPTION_FIRST = (
    " Where the description says how the picture should be (its background, pose, framing or look), follow it over "
    "the rest of this."
)
DESCRIPTION_FIRST_STYLED = (
    " Where the description says how the picture should be (its background, pose, framing or look), follow it over "
    "the rest of this, the style included."
)


def without_description_first(basis: str) -> str | None:
    """A reference image's hash basis as its request was before it ended on DESCRIPTION_FIRST, or None for one that
    doesn't."""
    for ending in (DESCRIPTION_FIRST_STYLED, DESCRIPTION_FIRST):
        if basis.endswith(ending):
            return basis.removesuffix(ending)
    return None


# Where the words about the main image a character's extra image is drawn with end, and its own request starts.
DRAWN_AS = "Draw them as follows. "


def drawn_with_main(name: str, described: bool) -> str:
    """What a character's extra image drawn with the main image is told of it, before its own request: to keep the
    person, and unless the image is described in full (a costume, an injury), their clothes too."""
    clothes = "" if described else " and clothes"
    return (
        f"Image 1 is the main reference image of {name}. Keep them the same person, with the same face, hair, skin, "
        f"build and age{clothes}, in a new reference image. {DRAWN_AS}"
    )


def must_match(entry: object) -> TypeGuard[Prop]:
    return isinstance(entry, Prop) and entry.must_match


def must_match_message(name: str) -> str:
    return f"Upload a reference image of {name}: it must match the real object exactly, so it isn't generated"
