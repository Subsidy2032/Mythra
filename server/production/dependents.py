"""What another take of an output puts out of date: the outputs made from its take in use, directly or through others.

Each step says what its outputs are made from (Step.affected_by): their dependencies, and what they read without
waiting for it, such as lip sync's speaker marked on the keyframe in use. Following that back from an output reaches
the outputs another take of it changes; those with a take in use are its dependents, the ones it puts out of date or
asks something of the user for again. The pipeline answers for one scene's output (Pipeline.dependents) and for a
reference image, which every scene can use (Pipeline.asset_dependents).
"""

from collections.abc import Iterable
from dataclasses import dataclass

from server.production.context import StepContext
from server.production.target import Action


@dataclass(frozen=True)
class Dependent(Action):
    """An output another take puts out of date, and what it then asks of the user again, said for them to read (see
    Step.asks_again), or None."""

    asks: str | None = None


def in_scene(ctx: StepContext, output: Action) -> list[Dependent]:
    """The context's scene's outputs made from output, directly or through others, that have a take in use, in step
    order, each with what it asks of the user again."""
    outputs = [Action(step.NAME, target) for step in ctx.workflow.steps for target in step.targets(ctx)]
    made_from: dict[Action, list[Action]] = {}
    for each in outputs:
        for dep_name, dep_target in ctx.workflow.step(each.step).affected_by(ctx, each.target):
            made_from.setdefault(Action(dep_name, dep_target), []).append(each)
    reached: set[Action] = set()
    queue = [output]
    while queue:
        for each in made_from.get(queue.pop(), []):
            if each not in reached:
                reached.add(each)
                queue.append(each)
    changed = reached | {output}
    return [
        Dependent(each.step, each.target, ctx.workflow.step(each.step).asks_again(ctx, each.target, changed))
        for each in outputs
        if each in reached and ctx.selected_take(each.step, each.target) is not None
    ]


def in_scenes(scene_ctxs: Iterable[StepContext], output: Action) -> list[Dependent]:
    """The dependents of output (one every scene can use, such as a reference image) in each scene, in the contexts'
    order."""
    return [found for ctx in scene_ctxs for found in in_scene(ctx, output)]
