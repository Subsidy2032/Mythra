"""What outputs, shots, scenes and projects are expected to cost, next to what's been spent on them.

An output's expected cost is what it will have cost once it's made: what's been spent on it, and while it still needs
work (it isn't made yet, failed or is out of date), what one take of it costs with its step's model now (its per_take)
times how many takes the user usually makes of that step's outputs (Ledger.takes_per_output, 1 without history). An
output that's done costs what it cost, so a finished shot or scene expects nothing more; a take made before costs were
recorded counts at what a take costs now. A take's cost comes from the request the step would send
(Step.size), in its provider's units (BaseClient.expected_usage), priced (Prices.cost). What a request can't tell, such
as how long a text model's reply is, comes from the user's earlier calls of the step with the model; without any, it's
left out, and the estimate says so.

A shot's expected cost is its outputs'; a scene's its shots' plus its own outputs' (the script, music and ambience); a
project's its scenes' plus its reference images', which every scene shares.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from server.clients.base_client import BaseClient, ClientNotFoundError
from server.clients.usage import Size, Usage
from server.costs.ledger import Ledger, OutputKey, ProjectSpending, Spent, TakesPerOutput
from server.costs.prices import Prices
from server.production.context import StepContext
from server.production.models import Take
from server.production.steps.base_step import Step, StepError
from server.production.target import Target


@dataclass
class Costs:
    """What something has cost, and what it's expected to cost in all once it's made. gaps says what the expected cost
    leaves out (outputs whose cost isn't known, or only partly); to_make, how many of its outputs still need work that
    costs something (subtitles out of date cost nothing to make again)."""

    spent: Spent = field(default_factory=Spent)
    expected: Decimal = Decimal(0)
    gaps: list[str] = field(default_factory=list)
    to_make: int = 0

    @property
    def complete(self) -> bool:
        return not self.gaps

    @property
    def finished(self) -> bool:
        """Whether nothing that costs anything is left to make, so it's expected to cost what it has."""
        return not self.to_make

    def add_output(self, output: "OutputCost") -> None:
        self.expected += output.expected or 0
        self.to_make += output.needs_work and output.per_take != 0
        if output.gap is not None:
            self.add_gaps([output.gap])

    def add_gaps(self, gaps: Iterable[str]) -> None:
        """Add what's left out, each kind once, however many outputs it's of."""
        self.gaps.extend(gap for gap in gaps if gap not in self.gaps)


@dataclass(frozen=True)
class OutputCost:
    step: str
    target: Target
    spent: Spent
    # What one more take costs with the step's model now: 0 when a run calls no model or its platform costs nothing,
    # None when it isn't known.
    per_take: Decimal | None
    # The model that take would call ("platform/id"), or None when it calls none.
    model: str | None
    # How many takes the user usually makes of the step's outputs.
    takes_per_output: float
    # What it will have cost once it's made: spent, and per_take times takes_per_output while it needs work.
    expected: Decimal | None
    # Whether it still needs work: it isn't made yet, failed or is out of date.
    needs_work: bool = False
    # Why expected isn't known, or leaves something out; None when it's whole.
    gap: str | None = None
    # The same of per_take, also for an output that's done.
    take_gap: str | None = None


@dataclass(frozen=True)
class OutputCosts:
    """One output's costs, with what each of its takes cost (for takes whose calls were recorded; None for one whose
    price wasn't known)."""

    output: OutputCost
    takes: dict[int, Decimal | None]
    # What changing each of its takes as described costs, for those that can be, without reference images: 0 when it
    # costs nothing, None when it isn't known; with what that leaves out, or why it isn't known.
    changes: dict[int, tuple[Decimal | None, str | None]]


@dataclass(frozen=True)
class SceneCosts:
    # The whole scene: spent on any of its outputs; expected for its shots and its own outputs.
    total: Costs
    # The scene's own outputs, not a shot's: the script, music and ambience (subtitles and assembly cost nothing).
    scene: Costs
    # Each shot of the script, in its order.
    shots: dict[str, Costs]
    # Every output of the scene, as in its status, with the reference images its outputs wait for (they count toward
    # the project, not the scene, and a run of it doesn't make them).
    outputs: list[OutputCost]
    # By step, the takes the user usually makes of an output, where they have made any.
    takes_per_output: dict[str, float]


@dataclass(frozen=True)
class ProjectCosts:
    # Spent on anything for the project; expected for its scenes and reference images.
    total: Costs
    scenes: dict[int, Costs]
    references: Costs
    # Spent on the project outside its scenes and reference images: suggestions, and outputs since deleted.
    other: Spent


class Estimator:
    """Estimates as one user works: their takes per output and typical usage, read once."""

    def __init__(
        self,
        prices: Prices,
        takes_per_output: dict[str, TakesPerOutput],
        typical_usage: dict[tuple[str, str], Usage],
    ) -> None:
        self.prices = prices
        self._takes_per_output = takes_per_output
        self._typical_usage = typical_usage

    @classmethod
    def for_user(cls, ledger: Ledger, user_id: int | None) -> "Estimator":
        return cls(ledger.prices.current_prices(), ledger.takes_per_output(user_id), ledger.typical_usage(user_id))

    def takes_per_output(self, step: str) -> float:
        known = self._takes_per_output.get(step)
        return 1.0 if known is None else known.average

    def averages(self) -> dict[str, float]:
        return {step: known.average for step, known in self._takes_per_output.items()}

    def output(
        self, ctx: StepContext, step: Step, target: Target, spent: Spent | None, needs_work: bool
    ) -> OutputCost:
        """What an output has cost, and is expected to cost in all once it's made."""
        spent = spent or Spent()
        per_take, take_gap, model = self._take(ctx, step, target)
        takes = self.takes_per_output(step.NAME)
        # Takes made before costs were recorded count at what a take costs now; the rest of a made output is known.
        coming = spent.unrecorded + (Decimal(str(takes)) if needs_work else 0)
        gap = take_gap if coming else None
        expected = None if per_take is None and coming else spent.cost + (per_take or 0) * coming
        return OutputCost(step.NAME, target, spent, per_take, model, takes, expected, needs_work, gap,
                          take_gap)

    def per_take(self, ctx: StepContext, step: Step, target: Target) -> tuple[Decimal | None, str | None]:
        """What one take of an output costs with the step's model now, and what that leaves out, if anything."""
        cost, gap, _ = self._take(ctx, step, target)
        return cost, gap

    def _take(self, ctx: StepContext, step: Step, target: Target) -> tuple[Decimal | None, str | None, str | None]:
        """The same, and the model that take would call, or None when it calls none."""
        if step.MODEL_TYPE is None:
            return Decimal(0), None, None
        try:
            size = step.size(ctx, target)
        except StepError as error:
            # How much it asks of the model isn't known yet, but it's this one it asks.
            model = ctx.model(step)
            if self.prices.costs_nothing(model.platform):
                return Decimal(0), None, str(model)
            return None, f"{step.LABEL}: {error}", str(model)
        return (Decimal(0), None, None) if size is None else self._call(ctx, step, size)

    def per_change(self, ctx: StepContext, step: Step, target: Target, take: Take) -> tuple[Decimal | None, str | None]:
        """What changing a take as described costs with the step's model now, without reference images, and what that
        leaves out, if anything."""
        try:
            size = step.change_size(ctx, target, take)
        except StepError as error:
            return None, f"{step.LABEL}: {error}"
        cost, gap, _ = self._call(ctx, step, size)
        return cost, gap

    def _call(self, ctx: StepContext, step: Step, size: Size) -> tuple[Decimal | None, str | None, str | None]:
        """What a run of this size costs with the step's model, what that leaves out, and the model."""
        model = ctx.model(step)
        # Such a platform's models cost nothing whether or not they can run here, so no client is made to ask.
        if self.prices.costs_nothing(model.platform):
            return Decimal(0), None, str(model)
        try:
            client = BaseClient.get_client_class(model.platform, model.type)(model)
        except ClientNotFoundError as error:
            return None, f"{step.LABEL}: {error}", str(model)
        usage = client.expected_usage(size)
        typical = self._typical_usage.get((step.NAME, str(model)), {})
        unknown = []
        for meter in client.meters():
            if meter not in usage:
                if meter in typical:
                    usage[meter] = typical[meter]
                # One that costs nothing isn't missed.
                elif (self.prices.rates(model) or {}).get(meter) != 0:
                    unknown.append(meter.replace("_", " "))
        if size.calls != 1:
            usage = {meter: value * size.calls for meter, value in usage.items()}
        priced = self.prices.cost(model, usage)
        if priced.cost is None:
            return None, f"{step.LABEL}: {priced.reason}", str(model)
        if unknown:
            gap = f"{step.LABEL} leaves out its {', '.join(unknown)} until a take has been made with {model}"
            return priced.cost, gap, str(model)
        return priced.cost, None, str(model)


# Whether an output still needs work (Pipeline's state of it is pending, failed or stale).
type NeedsWork = Callable[[StepContext, Step, Target], bool]


def scene_costs(
    ctx: StepContext, steps: Sequence[Step], estimator: Estimator, spending: ProjectSpending, needs_work: NeedsWork
) -> SceneCosts:
    """A scene's costs (ctx has the scene loaded)."""
    number = ctx.current_scene.number
    shot_ids = [shot.assigned_id for shot in ctx.shots()]
    total, own = Costs(), Costs()
    shots = {shot: Costs() for shot in shot_ids}
    outputs = []
    current = set()
    for step in steps:
        for target in step.targets(ctx):
            key = (None if target.is_asset else number, target.slot_key(step.NAME))
            current.add(key)
            output = estimator.output(ctx, step, target, spending.by_output.get(key), needs_work(ctx, step, target))
            outputs.append(output)
            if target.is_asset:
                continue
            total.add_output(output)
            (own if target.shot is None else shots[target.shot]).add_output(output)
    for (scene, key), spent in spending.by_output.items():
        if scene != number:
            continue
        total.spent.add(spent)
        _, target = Target.from_slot_key(key, scene)
        # Spent on an output the scene no longer has (a shot taken out of the script, a staging where it was staged
        # before): part of what it cost.
        gone = spent.cost if (scene, key) not in current else Decimal(0)
        total.expected += gone
        if target.shot is None:
            own.spent.add(spent)
            own.expected += gone
        elif target.shot in shots:
            shots[target.shot].spent.add(spent)
    if ctx.script_take(ctx.current_scene) is None:
        gap = "The shots are estimated once the script is written"
        total.add_gaps([gap])
        own.add_gaps([gap])
    return SceneCosts(total, own, shots, outputs, estimator.averages())


def project_costs(
    project_ctx: StepContext,
    scene_ctxs: Iterable[StepContext],
    steps: Sequence[Step],
    bible: Iterable[tuple[Step, Target]],
    estimator: Estimator,
    spending: ProjectSpending,
    needs_work: NeedsWork,
) -> ProjectCosts:
    """A project's costs: each scene's (from its loaded context), its bible's outputs' (reference images, and the
    locations' sets), and what's left over."""
    scenes = {
        ctx.current_scene.number: scene_costs(ctx, steps, estimator, spending, needs_work).total for ctx in scene_ctxs
    }
    reference_costs = Costs()
    for bible_step, target in bible:
        key: OutputKey = (None, target.slot_key(bible_step.NAME))
        output = estimator.output(project_ctx, bible_step, target, spending.by_output.get(key),
                                  needs_work(project_ctx, bible_step, target))
        reference_costs.add_output(output)
        reference_costs.spent.add(output.spent)
    total = Costs(spent=Spent().add(spending.total))
    for costs in [*scenes.values(), reference_costs]:
        total.expected += costs.expected
        total.to_make += costs.to_make
        total.add_gaps(costs.gaps)
    other = Spent(
        spending.total.cost - sum((costs.spent.cost for costs in [*scenes.values(), reference_costs]), Decimal(0)),
        spending.total.unpriced - sum(costs.spent.unpriced for costs in [*scenes.values(), reference_costs]),
    )
    # What was spent outside them (suggestions) is part of what the project cost too.
    total.expected += other.cost
    return ProjectCosts(total, scenes, reference_costs, other)
