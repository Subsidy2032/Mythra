"""Whether an output is done, or a run makes it: the one place that decides it."""

from typing import TYPE_CHECKING, Literal, NamedTuple

from server.production.steps.base_step import Fit, Plan, Step, StepError
from server.production.target import Target

if TYPE_CHECKING:
    from server.production.context import StepContext

SlotState = Literal["pending", "done", "skipped", "failed", "stale"]
NEEDS_WORK = ("pending", "failed", "stale")
SATISFIED = ("done", "skipped")
# What the pages call each state, as a badge shows it. A client gets them from GET /project-rules (StateOut), so the
# words are written here only.
STATE_LABELS: dict[SlotState, str] = {
    "pending": "Not made yet",
    "done": "Done",
    "skipped": "Not needed",
    "failed": "Failed",
    "stale": "Out of date",
}
# What a message calls each state: its label in lower case, since a message says it after other words
# ("… for character Hero (out of date)"), as step_label says a step's.
STATE_WORDS: dict[SlotState, str] = {state: label.lower() for state, label in STATE_LABELS.items()}


class Standing(NamedTuple):
    """An output's state; what keeps it from being made, or else why it failed, is out of date or isn't needed, when
    there's a reason; what its step's plan refuses, if it does, whether or not what it's made from is done; and the
    plan, None when it's refused."""

    state: SlotState
    message: str | None
    refusal: str | None = None
    plan: Plan | None = None


def output_state(ctx: "StepContext", step: Step, target: Target, *, but_for_error: bool = False) -> Standing:
    """Where an output stands. but_for_error: where it would if its last run hadn't failed, such as done while the take
    in use is still what its step would make, though another one was refused."""
    try:
        plan, refusal = ctx.plan(step, target), None
    except StepError as error:
        plan, refusal = None, str(error)
    error = None if but_for_error else ctx.slot(step.NAME, target).error
    return _standing(ctx, step, target, plan, refusal, error)._replace(plan=plan)


def _standing(
    ctx: "StepContext", step: Step, target: Target, plan: Plan | None, refusal: str | None, error: str | None
) -> Standing:
    """Where an output stands, by its step's plan, or what the plan refuses, and why its last run failed, if it did."""
    slot = ctx.slot(step.NAME, target)

    def made_from_plan(recorded: str) -> bool:
        return plan is not None and ctx.made_from(step, target, plan, recorded)

    # What the scene does without isn't made; one that's done stays so, for when it's put back.
    unneeded = step.unneeded(ctx, target)
    if unneeded is not None:
        made = slot.selected_take() if error is None else None
        kept = made is not None and made_from_plan(made.input_hash)
        return Standing("done", None) if kept else Standing("skipped", unneeded)
    # What the plan says isn't needed is skipped from the start, saying why, without a run having to find out;
    # a take still in use from before is stale, so a run clears it. One of a place of the scene (its staging) stays for
    # when it's needed there again, since nothing is made from it until then.
    if plan is not None and plan.skip_reason is not None:
        clears = slot.selected is not None and step.SCOPE != "place"
        return Standing("stale" if clears else "skipped", plan.skip_reason)
    if error is not None:
        # What keeps it from being made now, before why its last run failed, which is said again once it can be.
        return Standing("failed", refusal or error, refusal)
    if slot.skipped_hash is not None:
        return Standing("skipped" if made_from_plan(slot.skipped_hash) else "stale", refusal, refusal)
    take = slot.selected_take()
    if take is None:
        return Standing("pending", refusal, refusal)
    problem = step.check_take(ctx, take)
    if problem is not None:
        return Standing("failed", problem, refusal)
    reason = step.outdated(ctx, take)
    if reason is not None:
        return Standing("stale", refusal or reason, refusal)
    if made_from_plan(take.input_hash):
        return Standing("done", None)
    # Its inputs have changed, which its step may know to make no difference to it.
    fit = step.fit(ctx, target, take, plan) if plan is not None else Fit()
    return Standing("done", None) if fit.kept else Standing("stale", refusal or fit.reason, refusal)
