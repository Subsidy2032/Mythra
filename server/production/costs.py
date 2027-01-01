"""What the pipeline's model calls cost: recording them in the ledger as they're made, and what outputs, scenes and
projects have cost and are expected to cost as a user works (server/costs/).

Every model call is recorded with what it was for (a take of an output, a change, a suggestion, a voice sample), and
the ledger failing leaves its cost unrecorded rather than failing what the call made. Estimates need to know whether
an output still needs work, which is its state (output_state in states.py), so the pipeline passes that in.
"""

import logging
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from server.catalog import ModelNotFoundError
from server.clients.logged_client import Call
from server.costs import estimates
from server.costs.estimates import Estimator, NeedsWork, OutputCosts, ProjectCosts, SceneCosts
from server.costs.ledger import ChargeKind, Ledger
from server.costs.prices import Priced, Prices
from server.logs import log_event
from server.production.context import StepContext
from server.production.steps.base_step import Step
from server.production.steps.registry import all_steps
from server.production.steps.script_step import ScriptStep
from server.production.steps.staged import SET, set_target, staged_location, stages
from server.production.target import Action, Target, bible_image_targets

logger = logging.getLogger(__name__)


# Recording

def record(ledger: Ledger, calls: list[Call], **charge: Any) -> list[Priced]:
    """Record model calls in the ledger (see Ledger.record), returning their costs. The ledger failing leaves their
    costs unrecorded rather than failing what they made."""
    try:
        return ledger.record(calls, **charge)
    except Exception:
        log_event(logger, logging.ERROR, "model calls not recorded", exc_info=True, calls=len(calls))
        return []


def record_take(
    ledger: Ledger, ctx: StepContext, step: Step, target: Target, take: int | None, *, kind: ChargeKind = "take"
) -> None:
    """Record the model calls a run or a change of an output made, with the take they made, or None when it wasn't
    made or saved."""
    record(ledger, ctx.take_calls(), user_id=ctx.user_id, project_id=ctx.project.id, kind=kind, step=step.NAME,
           target=target, take=take)


def total(priced: list[Priced]) -> Decimal | None:
    """What some calls cost in all, None when any's cost isn't known (or there were none)."""
    if not priced or any(each.cost is None for each in priced):
        return None
    return sum((each.cost for each in priced if each.cost is not None), Decimal(0))


# Estimates, as user_id works

def of_scene(ledger: Ledger, ctx: StepContext, user_id: int | None, needs_work: NeedsWork) -> SceneCosts:
    """What the context's scene, its shots and each of its outputs have cost and are expected to cost."""
    estimator = Estimator.for_user(ledger, user_id)
    spending = ledger.project_spending(ctx.project.id)
    return estimates.scene_costs(ctx, ctx.workflow.steps, estimator, spending, needs_work)


def of_project(
    ledger: Ledger,
    ctx: StepContext,
    scene_ctxs: Iterable[StepContext],
    user_id: int | None,
    needs_work: NeedsWork,
) -> ProjectCosts:
    """What the context's project, each of its scenes (from their loaded contexts) and its bible's outputs (its
    reference images, and the sets of the locations its scenes are staged at) have cost and are expected to cost."""
    estimator = Estimator.for_user(ledger, user_id)
    spending = ledger.project_spending(ctx.project.id)
    scenes = list(scene_ctxs)
    bible = [(all_steps()["reference_image"], target) for target in bible_image_targets(ctx.project)]
    if stages(ctx):
        locations = dict.fromkeys(location for scene in scenes if (location := staged_location(scene)) is not None)
        bible += [(ctx.workflow.step(SET), set_target(location)) for location in locations]
    return estimates.project_costs(ctx, scenes, ctx.workflow.steps, bible, estimator, spending, needs_work)


def can_cost(ledger: Ledger, ctx: StepContext, outputs: Iterable[Action]) -> bool:
    """Whether making these outputs of the context's scene can cost something: one whose run calls no model, or a model
    that's free, costs nothing, and one whose cost isn't known counts as one that costs. With the script among them,
    any step of the workflow counts whose model isn't free: another script can ask for what this one does without, such
    as music."""
    outputs = list(outputs)
    prices = ledger.prices.current_prices()
    if any(output.step == ScriptStep.NAME for output in outputs):
        return any(_model_can_cost(prices, ctx, step) for step in ctx.workflow.steps if step.MODEL_TYPE is not None)
    # What a take costs now says it, whoever works and however they do.
    estimator = Estimator(prices, {}, {})
    return any(
        estimator.per_take(ctx, ctx.workflow.step(output.step), output.target) != (0, None) for output in outputs
    )


def of_takes(estimator: Estimator, ctx: StepContext, outputs: Iterable[Action]) -> tuple[Decimal, int]:
    """What one take of each of these outputs of the context's scene costs together, as far as it's known, and how many
    of them cost more than that, or can: nothing of what they cost is known, or not all (a text model's reply, before
    there's been one to go by)."""
    prices = [estimator.per_take(ctx, ctx.workflow.step(each.step), each.target) for each in outputs]
    known = sum((price for price, _ in prices if price is not None), Decimal(0))
    return known, sum(price is None or left_out is not None for price, left_out in prices)


def _model_can_cost(prices: Prices, ctx: StepContext, step: Step) -> bool:
    try:
        return not prices.costs_nothing(ctx.model(step).platform)
    except ModelNotFoundError:
        # Its type has no default model to take, so what it'll cost isn't known.
        return True


def of_output(
    ledger: Ledger, ctx: StepContext, step: Step, target: Target, user_id: int | None, needs_work: bool
) -> OutputCosts:
    """What one output, and each of its takes, cost, and what another take, and a change of the one in use, cost."""
    project_id = ctx.project.id
    spent = ledger.project_spending(project_id).by_output.get((target.scene, target.slot_key(step.NAME)))
    estimator = Estimator.for_user(ledger, user_id)
    output = estimator.output(ctx, step, target, spent, needs_work)
    take = ctx.selected_take(step.NAME, target)
    change = (None, None)
    if take is not None and step.can_change(ctx, take):
        change = estimator.per_change(ctx, step, target, take)
    return OutputCosts(output, ledger.take_costs(project_id, step.NAME, target), *change)
