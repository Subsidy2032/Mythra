"""Makes a reference image for a character, location or prop in the bible, so they look the same in every shot:
its main image, or an extra one showing what the extra image's label says (a side view, an open box), drawn from its
own description in place of the entry's when it has one.

Must-match props (a real product) are never generated: their reference images have to be uploaded.
"""

from typing import TYPE_CHECKING, TypeGuard

from server.clients.payloads import ImageInput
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
        """The reference images the scene's outputs wait for, each listed once, shot by shot: those its keyframes,
        end frames and videos send (one that no model takes isn't made), then those its other outputs are made from
        (lip sync's, for finding the speaker, past what the models take). A scene run doesn't make them (they're the
        project's, made by their own jobs), but lists them, so the scene shows what it waits for."""
        others = {
            step: set(step.targets(ctx))
            for step in ctx.workflow.steps
            if step.SCOPE == "shot" and not step.SENDS_REFERENCES and step.NAME != self.NAME
        }
        targets = []
        for shot in ctx.shots():
            found = [target for target, steps in shot_references(ctx, shot) if steps]
            at = Target.for_shot(ctx.current_scene.number, shot.assigned_id)
            for step, made in others.items():
                if at in made:
                    found += [target for name, target in step.dependencies(ctx, at) if name == self.NAME]
            for target in found:
                if target not in targets:
                    targets.append(target)
        return targets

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
        return super().size(ctx, target)

    def plan(self, ctx, target):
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
        # An uploaded image of a real object stays right when its description or the style changes.
        hash_basis = {"must_match": True} if must_match(entry) else before_one_picture(request.prompt)
        return Plan(prompt=request.prompt, params={"aspect_ratio": request.aspect_ratio}, hash_basis=hash_basis)

    def produce(self, ctx, target, plan):
        entry = ctx.project.asset(*target.asset_ref)
        if must_match(entry):
            raise StepError(must_match_message(entry.name))
        request = ImageInput(prompt=plan.prompt, aspect_ratio=plan.params["aspect_ratio"])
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
    place of the entry's description; also used for suggested images (server/production/suggestions.py)."""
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
    if style:
        prompt += f" Style: {style}"
    return ImageInput(prompt=one_picture(prompt), aspect_ratio=aspect_ratio)


def must_match(entry: object) -> TypeGuard[Prop]:
    return isinstance(entry, Prop) and entry.must_match


def must_match_message(name: str) -> str:
    return f"Upload a reference image of {name}: it must match the real object exactly, so it isn't generated"
