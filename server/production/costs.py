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

from server.clients.logged_client import Call
from server.costs import estimates
from server.costs.estimates import Estimator, NeedsWork, OutputCosts, ProjectCosts, SceneCosts
from server.costs.ledger import ChargeKind, Ledger
from server.costs.prices import Priced
from server.logs import log_event
from server.production.context import StepContext
from server.production.steps.base_step import Step
from server.production.steps.registry import all_steps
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
    """Whether making any of these outputs of the context's scene can cost something: one whose run calls no model, or
    a model that's free, costs nothing, and one whose cost isn't known counts as one that costs."""
    # What a take costs now says it, whoever works and however they do.
    estimator = Estimator(ledger.prices.current_prices(), {}, {})
    return any(
        estimator.per_take(ctx, ctx.workflow.step(output.step), output.target) != (0, None) for output in outputs
    )


def of_output(
    ledger: Ledger, ctx: StepContext, step: Step, target: Target, user_id: int | None, needs_work: bool
) -> OutputCosts:
    """What one output, and each of its takes, cost, and what another take costs."""
    project_id = ctx.project.id
    spent = ledger.project_spending(project_id).by_output.get((target.scene, target.slot_key(step.NAME)))
    output = Estimator.for_user(ledger, user_id).output(ctx, step, target, spent, needs_work)
    return OutputCosts(output, ledger.take_costs(project_id, step.NAME, target))
