"""What another take of an output puts out of date: the outputs made from its take in use, directly or through others.

Each step says what its outputs are made from (Step.affected_by): their dependencies, and what they read without
waiting for it, such as lip sync's speaker marked on the keyframe in use. Following that back from an output reaches
the outputs another take of it changes; those with a take in use are its dependents, the ones it puts out of date or
asks something of the user for again. The pipeline answers for one scene's output (Pipeline.dependents) and for a
reference image, which every scene can use (Pipeline.asset_dependents).

One of the output's own takes, put back in use, keeps what was made from it. Each dependent says which of them do
(kept_by), found by what its status would say with that take in use, which is what choosing the take says.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from server.production.context import StepContext
from server.production.states import NEEDS_WORK, output_state
from server.production.target import Action


@dataclass(frozen=True)
class Dependent(Action):
    """An output another take puts out of date, and what it then asks of the user again, said for them to read (see
    Step.asks_again), or None. kept_by: the other takes of the output asked about, by number, that don't put it out of
    date when put in use, since it was made from them, directly or through outputs that were, or isn't in the scene
    with them (a shot another script hasn't)."""

    asks: str | None = None
    kept_by: tuple[int, ...] = ()


def in_scene(ctx: StepContext, output: Action) -> list[Dependent]:
    """The context's scene's outputs made from output, directly or through others, that have a take in use, in step
    order, each with what it asks of the user again and which of output's other takes keep it."""
    outputs = [Action(step.NAME, target) for step in ctx.workflow.steps for target in step.targets(ctx)]
    made_from: dict[Action, list[Action]] = {}
    for each in outputs:
        for dep_name, dep_target in ctx.workflow.step(each.step).affected_by(ctx, each.target):
            made_from.setdefault(Action(dep_name, dep_target), []).append(each)

    def reached_from(first: Iterable[Action]) -> set[Action]:
        """Those outputs and what's made from them, directly or through others."""
        reached: set[Action] = set()
        queue = list(first)
        while queue:
            each = queue.pop()
            if each not in reached:
                reached.add(each)
                queue.extend(made_from.get(each, []))
        return reached

    direct = made_from.get(output, [])
    reached = reached_from(direct)
    # What each of the output's other takes would put out of date in use: what's made straight from the output and
    # would need work with that take, and what's made from those. The rest is kept by it.
    slot = ctx.slot(output.step, output.target) if direct else None
    others = [] if slot is None else [take.number for take in slot.takes if take.number != slot.selected]
    with_take = {number: reached_from(_out_of_date_with(ctx, output, number, direct)) for number in others}
    changed = reached | {output}
    return [
        Dependent(
            each.step,
            each.target,
            ctx.workflow.step(each.step).asks_again(ctx, each.target, changed),
            tuple(number for number, put in with_take.items() if each not in put),
        )
        for each in outputs
        if each in reached and ctx.selected_take(each.step, each.target) is not None
    ]


def _out_of_date_with(ctx: StepContext, output: Action, take: int, direct: list[Action]) -> list[Action]:
    """Those of direct, the outputs made straight from output, that would need work with take in use: the ones whose
    status would say so once it's chosen. The context has the take in use only while it's asked, and isn't saved."""
    slot = ctx.slot(output.step, output.target)
    in_use, slot.selected = slot.selected, take
    try:
        return [each for each in direct if _needs_work(ctx, each)]
    finally:
        slot.selected = in_use


def _needs_work(ctx: StepContext, output: Action) -> bool:
    """Whether an output needs work as the context stands: it isn't made, or is out of date. One that isn't needed
    there doesn't (a narrated shot's lip sync, the music of a script without any), though it's out of date while it has
    a take in use: a run only takes that out of the scene. Nor does one its step has no target for there, such as a
    shot's under a script without the shot. So nothing made after them does for their sake."""
    step = ctx.workflow.step(output.step)
    if output.target not in step.targets(ctx):
        return False
    state = output_state(ctx, step, output.target)
    return state.state in NEEDS_WORK and (state.plan is None or state.plan.skip_reason is None)


def in_scenes(scene_ctxs: Iterable[StepContext], output: Action) -> list[Dependent]:
    """The dependents of output (one every scene can use, such as a reference image) in each scene, in the contexts'
    order."""
    return [found for ctx in scene_ctxs for found in in_scene(ctx, output)]
