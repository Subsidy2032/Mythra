"""What another take of an output puts out of date: the outputs made from its take in use, directly or through others.

Each step says what its outputs are made from (Step.affected_by): their dependencies, and what they read without
waiting for it, such as lip sync's speaker marked on the keyframe in use. Following that back from an output reaches
the outputs another take of it changes; those with a take in use are its dependents, the ones it puts out of date or
asks something of the user for again. The pipeline answers for one scene's output (Pipeline.dependents) and for a
reference image, which every scene can use (Pipeline.asset_dependents).

One of the output's own takes, put back in use, keeps what was made from it. Each dependent says which of them do
(kept_by), found by what its status would say with that take in use, which is what choosing the take says.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

from server.production.context import StepContext
from server.production.media import json_hash
from server.production.models import Slot, Take
from server.production.states import NEEDS_WORK, output_state
from server.production.steps.base_step import WHOLE
from server.production.target import Action


@dataclass(frozen=True)
class Dependent(Action):
    """An output another take puts out of date, and what it then asks of the user again, said for them to read (see
    Step.asks_again), or None. kept_by: the other takes of the output asked about, by number, that don't put it out of
    date when put in use, since it was made from them, directly or through outputs that were, or isn't in the scene
    with them (a shot another script hasn't). why: for a take that's checked before it's saved (put_out_by), what its
    status would say with it in use, where it's the take itself that puts it out of date and its step can tell: whose
    seat is gone from a staging's set."""

    asks: str | None = None
    kept_by: tuple[int, ...] = ()
    why: str | None = None


def in_scene(
    ctx: StepContext, output: Action, takes: Sequence[int] | None = None, already: Collection[Action] | None = None
) -> list[Dependent]:
    """The context's scene's outputs made from output, directly or through others, that have a take in use, in step
    order, each with what it asks of the user again and which of output's other takes keep it. takes: the takes that
    kept_by looks at instead, by number. already: the outputs that need work as it is (see put_out_by), which none of
    the takes puts out of date, nor what's made only from them, and the others are then judged but for why their last
    run failed."""
    outputs = [Action(step.NAME, target) for step in ctx.workflow.steps for target in step.targets(ctx)]
    made_from: dict[Action, list[Action]] = {}
    for each in outputs:
        for dep_name, dep_target in ctx.workflow.step(each.step).affected_by(ctx, each.target):
            made_from.setdefault(Action(dep_name, dep_target), []).append(each)

    def reached_from(first: Iterable[Action], but_for: Collection[Action] = ()) -> set[Action]:
        """Those outputs and what's made from them, directly or through others; but_for: not those, nor through them."""
        reached: set[Action] = set()
        queue = list(first)
        while queue:
            each = queue.pop()
            if each not in reached and each not in but_for:
                reached.add(each)
                queue.extend(made_from.get(each, []))
        return reached

    direct = made_from.get(output, [])
    reached = reached_from(direct)
    # What each of the output's other takes would put out of date in use: what's made straight from the output and
    # would need work with that take, and what's made from those. The rest is kept by it.
    slot = ctx.slot(output.step, output.target) if direct else None
    others = takes
    if others is None:
        others = [] if slot is None else [take.number for take in slot.takes if take.number != slot.selected]
    with_take = {
        number: reached_from(_out_of_date_with(ctx, output, number, direct, already is not None), already or ())
        for number in others
    }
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


def put_out_by(ctx: StepContext, output: Action, content: dict[str, Any]) -> list[Dependent]:
    """What a take of output with this JSON content would put out of date in use, that isn't already, for content that
    isn't saved: of those in_scene lists, the ones it wouldn't keep, but for those that need work already, whatever
    the take. One that failed when it was made again doesn't, while its take in use is still good: another take of
    what it's made from puts that out of date. Nor does one that's out of date of which the take would have more made
    again than is now (Step.remade), such as a staging with one shot reworded that someone would lose their seat in. The
    context has the take among the output's only while it's asked, and isn't saved."""
    slot = ctx.slot(output.step, output.target)
    if slot.selected is None:
        return []

    def remade(outputs: Iterable[Action]) -> dict[Action, frozenset[str]]:
        """What of each of these outputs' takes in use a run makes again as the context stands."""
        takes = {each: ctx.selected_take(each.step, each.target) for each in outputs}
        return {each: ctx.workflow.step(each.step).remade(ctx, each.target, take)
                for each, take in takes.items() if take is not None}

    already = {
        Action(step.NAME, target) for step in ctx.workflow.steps for target in step.targets(ctx)
        if output_state(ctx, step, target, but_for_error=True).state in NEEDS_WORK
    }
    before = remade(already)
    with _with_take(slot, content) as number:
        with _in_use(slot, number):
            more = {each for each, pieces in remade(before).items()
                    if WHOLE not in before[each] and pieces - before[each]}
        already -= more
        found = [each for each in in_scene(ctx, output, [number], already) if number not in each.kept_by]
        with _in_use(slot, number):
            standings = [output_state(ctx, ctx.workflow.step(each.step), each.target, but_for_error=True)
                         for each in found]
    return [replace(each, kept_by=(), why=standing.message if standing.state in NEEDS_WORK else None)
            for each, standing in zip(found, standings, strict=True)]


def _out_of_date_with(
    ctx: StepContext, output: Action, take: int, direct: list[Action], but_for_error: bool
) -> list[Action]:
    """Those of direct, the outputs made straight from output, that would need work with take in use: the ones whose
    status would say so once it's chosen (but_for_error: as output_state has it)."""
    with _in_use(ctx.slot(output.step, output.target), take):
        return [each for each in direct if _needs_work(ctx, each, but_for_error)]


@contextmanager
def with_content(ctx: StepContext, output: Action, content: dict[str, Any]) -> Iterator[None]:
    """The context with a take of output with this JSON content in use, only while something's asked of it, such as what
    it costs to make what that puts out of date: it isn't saved."""
    slot = ctx.slot(output.step, output.target)
    with _with_take(slot, content) as number, _in_use(slot, number):
        yield


@contextmanager
def _with_take(slot: Slot, content: dict[str, Any]) -> Iterator[int]:
    """The slot with another take, of this JSON content, among its own while something's asked of it, by number."""
    number = max((take.number for take in slot.takes), default=0) + 1
    # What it's made from (its input hash) says only whether it's out of date itself, which isn't asked.
    slot.takes.append(Take(number=number, content=content, content_hash=json_hash(content), input_hash=""))
    try:
        yield number
    finally:
        slot.takes.pop()


@contextmanager
def _in_use(slot: Slot, take: int) -> Iterator[None]:
    """The slot with one of its takes in use, only while something's asked of it: it isn't saved so."""
    in_use, slot.selected = slot.selected, take
    try:
        yield
    finally:
        slot.selected = in_use


def _needs_work(ctx: StepContext, output: Action, but_for_error: bool) -> bool:
    """Whether an output needs work as the context stands: it isn't made, or is out of date. One that isn't needed
    there doesn't (a narrated shot's lip sync, the music of a script without any), though it's out of date while it has
    a take in use: a run only takes that out of the scene. Nor does one its step has no target for there, such as a
    shot's under a script without the shot. So nothing made after them does for their sake."""
    step = ctx.workflow.step(output.step)
    if output.target not in step.targets(ctx):
        return False
    state = output_state(ctx, step, output.target, but_for_error=but_for_error)
    return state.state in NEEDS_WORK and (state.plan is None or state.plan.skip_reason is None)


def takes_used(scene_ctxs: Iterable[StepContext], output: str) -> Counter[int]:
    """Which takes of output (by its key) what's in use in these scenes was made from, by number, each with how much of
    it was: as those takes say they were given it, or count as made from it."""
    used: Counter[int] = Counter()
    for ctx in scene_ctxs:
        for take in filter(None, (slot.selected_take() for slot in ctx.current_scene.slots.values())):
            given = [each.take for each in take.inputs or [] if each.output == output]
            basis = take.based_on.takes if take.based_on is not None else []
            used.update({*given, *(each.take for each in basis if each.output == output)})
    return used


def in_scenes(
    scene_ctxs: Iterable[StepContext], output: Action, takes: Sequence[int] | None = None
) -> list[Dependent]:
    """The dependents of output (one every scene can use, such as a reference image) in each scene, in the contexts'
    order. takes: as in_scene has them."""
    return [found for ctx in scene_ctxs for found in in_scene(ctx, output, takes)]
