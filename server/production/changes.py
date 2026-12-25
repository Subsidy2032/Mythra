"""Changing a take by describing the change: which takes can be changed, with which images, and which are suggested.

A step says whether and how its model changes a take (Step.changeable, change_refusal, max_change_references and
change_request). This module checks a change against the project as a step context has it, and the pipeline makes it
(Pipeline.change_take): it loads the context, calls the model and saves the new take.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from server.constants.ai_platforms import ModelType
from server.production.context import StepContext
from server.production.models import MAX_CHANGE_CHARS, ChangeReferences, Take, TakeInput
from server.production.outputs import output_key, parse_output_key
from server.production.steps.base_step import ChangesContent, Step
from server.production.steps.registry import all_steps
from server.production.target import Target, asset_target, bible_image_targets


@dataclass(frozen=True)
class Reference:
    """An image sent with a change: what the change's words call it ("Mara, Side view"), its take, and that take as
    the new take records it among its inputs."""

    name: str
    take: Take
    input: TakeInput


def checked_words(change: str) -> str:
    """The change as described, without the space around it, raising ValueError when there's nothing or too much."""
    change = change.strip()
    if not change:
        raise ValueError("Describe the change to make")
    if len(change) > MAX_CHANGE_CHARS:
        raise ValueError(f"A change can be described in at most {MAX_CHANGE_CHARS} characters")
    return change


def change_source(ctx: StepContext, step: Step, target: Target, take: int) -> Take:
    """The take a change is made from, raising ValueError when the output or its model can't change one, and
    LookupError when the output has no such take."""
    _check_changeable(step)
    try:
        source = ctx.slot(step.NAME, target).take(take)
    except LookupError:
        raise LookupError(f"{step.NAME} for {ctx.describe(target)} has no take {take}") from None
    if source.media_key is None:
        raise ValueError(f"Take {take} of {step.NAME} for {ctx.describe(target)} has no file to change")
    refusal = step.change_refusal(ctx, ctx.model(step), source)
    if refusal is not None:
        raise ValueError(refusal)
    return source


def chosen_references(
    ctx: StepContext, step: Step, target: Target, references: Sequence[TakeInput]
) -> list[Reference]:
    """The references a change of the target's take sends, in order: raising ValueError for an output that isn't an
    image the change can send (see _image_output), one chosen twice, or more than the model takes, and LookupError
    for a take the output doesn't have."""
    own = output_key(step.NAME, target, target.scene)
    chosen: list[Reference] = []
    for reference in references:
        if reference.output == own:
            raise ValueError("The take being changed is sent already; choose images of other outputs as references")
        if any(each.input == reference for each in chosen):
            raise ValueError(f"Take {reference.take} of {reference.output} is chosen twice")
        image_step, image_target = _image_output(ctx, target, reference.output)
        name = _image_name(ctx, image_step, image_target)
        try:
            take = ctx.slot(image_step.NAME, image_target).take(reference.take)
        except LookupError:
            raise LookupError(f"{name[0].upper()}{name[1:]} has no take {reference.take}") from None
        if take.media_key is None:
            raise ValueError(f"Take {reference.take} of {name} has no file to send")
        chosen.append(Reference(name, take, TakeInput(output=reference.output, take=reference.take)))
    model = ctx.model(step)
    limit = step.max_change_references(model)
    if len(chosen) > limit:
        if not limit:
            raise ValueError(f"{model} takes no reference images with a change")
        raise ValueError(f"{model} takes at most {limit} reference image{'' if limit == 1 else 's'} with a change")
    return chosen


def offered_references(ctx: StepContext, step: Step, target: Target) -> ChangeReferences:
    """What a change of a take of the target's output can send as references (see ChangeReferences): for a scene's
    output, the scene's keyframes and end frames by shot, then the bible's reference images; for a reference image,
    the bible's others."""
    _check_changeable(step)
    if isinstance(step, ChangesContent):
        # Changed by the text model with words alone.
        return ChangeReferences(max=0, suggested={}, available=[])
    slot = ctx.slot(step.NAME, target)
    own = output_key(step.NAME, target, target.scene)
    bible = all_steps()["reference_image"]
    images = [(bible, each) for each in bible_image_targets(ctx.project)]
    if target.scene is not None:
        frames = _scene_images(ctx)
        # Each shot's stills together, in the order of the shots.
        shots = [Target.for_shot(target.scene, shot.assigned_id) for shot in ctx.shots()]
        images = [
            (ctx.workflow.step(name), shot) for shot in shots for name, made in frames.items() if shot in made
        ] + images
    available = []
    for image_step, image_target in images:
        key = output_key(image_step.NAME, image_target, target.scene)
        selected = ctx.selected_take(image_step.NAME, image_target)
        if key != own and selected is not None and selected.media_key is not None:
            available.append(TakeInput(output=key, take=selected.number))
    return ChangeReferences(
        max=step.max_change_references(ctx.model(step)),
        suggested={take.number: _suggested(ctx, step, target, take) for take in slot.takes},
        available=available,
    )


def _check_changeable(step: Step) -> None:
    if not step.changeable:
        raise ValueError(
            f"Only images and videos can be changed by describing the change, not a {step.LABEL.lower()} take"
        )


def _image_output(ctx: StepContext, target: Target, key: str) -> tuple[Step, Target]:
    """The image output a slot key names, which a change of the target's take can send as a reference: a bible
    reference image, or for a scene's output, a keyframe or end frame of one of the scene's shots. Raises ValueError
    for anything else."""
    try:
        step, image = parse_output_key(key, target.scene)
    except ValueError:
        # A reference image is in no scene, so a scene's output can't be read in it.
        if target.scene is None:
            raise ValueError("A reference image can be changed with other reference images only") from None
        raise
    if step.MODEL_TYPE is not ModelType.IMAGE:
        raise ValueError(f"Only images can be sent as references, and {key!r} isn't one")
    if image.is_asset:
        kind, asset_id = image.asset_ref
        return step, asset_target(ctx.project, kind, asset_id, image.image)
    if target.scene is None:
        raise ValueError("A reference image can be changed with other reference images only")
    if image.scene != target.scene:
        raise ValueError(f"Only the stills of {ctx.scene_name(target.scene)} can be sent as references")
    if image not in _scene_images(ctx).get(step.NAME, []):
        raise ValueError(f"No {step.LABEL.lower()} {key!r} in {ctx.scene_name(target.scene)}")
    return step, image


def _scene_images(ctx: StepContext) -> dict[str, list[Target]]:
    """The context's scene's still pictures of its shots (keyframes and end frames), by step, in the order of its
    shots."""
    return {
        step.NAME: step.targets(ctx)
        for step in ctx.workflow.steps
        if step.MODEL_TYPE is ModelType.IMAGE and step.SCOPE == "shot"
    }


def _image_name(ctx: StepContext, step: Step, target: Target) -> str:
    """What an image sent as a reference shows, as a change's words name it: a bible entry's name and an extra image's
    label ("Mara, Side view"), or a shot's still ("the keyframe of shot 2")."""
    if target.is_asset:
        entry = ctx.project.asset(*target.asset_ref)
        if entry is None:
            return target.asset_ref[1]
        extra = entry.extra_image(target.image) if target.image is not None else None
        return f"{entry.name}, {extra.label}" if extra is not None else entry.name
    return f"the {step.LABEL.lower()} of {ctx.shot_name(target.shot_id).lower()}"


def _suggested(ctx: StepContext, step: Step, target: Target, take: Take) -> list[TakeInput]:
    """The images a take was made from that a change of it can send, in the order it was given them: for a changed
    take, its references, then those of the take it was changed from, and so on back. Images no longer in the
    project, or that a change can't send, are left out."""
    own = output_key(step.NAME, target, target.scene)
    slot = ctx.slot(step.NAME, target)
    found: list[TakeInput] = []
    followed: set[int] = set()
    current: Take | None = take
    while current is not None and current.number not in followed:
        followed.add(current.number)
        earlier = None
        for each in current.inputs or []:
            if each.output == own:
                earlier = next((other for other in slot.takes if other.number == each.take), None)
                continue
            if each in found:
                continue
            try:
                image_step, image_target = _image_output(ctx, target, each.output)
                image = ctx.slot(image_step.NAME, image_target).take(each.take)
            except (ValueError, LookupError):
                continue
            if image.media_key is not None:
                found.append(each)
        current = earlier
    return found
