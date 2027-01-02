"""The ledger of model calls: each call's usage and cost, who it was for and what it made (the charges table).

Spending is read back by take, output, scene and project, and how a user works as how many takes they usually make of
each step's outputs. Rows outlive what they paid for: those of a project that was deleted for good lose their project
(one in the trash still has its own), and a deleted slot's keep its ID, which is never reused.

    ledger = Ledger(sessions, prices)
    ledger.record(calls, user_id=1, project_id="night-signal", kind="take", step="video", target=target, take=3)
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from server.clients.logged_client import Call
from server.clients.usage import Usage
from server.costs.prices import Priced, PriceSource
from server.db.tables import ChargeRow, SlotRow, TakeRow
from server.production.store import slot_key_of, target_matches
from server.production.target import Target

ChargeKind = Literal["take", "change", "suggestion", "voice_sample"]
# Kinds of call that make a take of an output, and count toward how many takes a user usually makes.
TAKE_KINDS = ("take", "change")
# Takes a model made (or changed); the others (uploaded, edited, a project track) cost nothing.
GENERATED_SOURCES = ("generated", "changed")
# Whether a take was made before costs were recorded, of takes with their charges, if any.
UNRECORDED = (
    TakeRow.source.in_(GENERATED_SOURCES),
    # Subtitles and assembly are made without a model, and cost nothing.
    TakeRow.model.is_not(None),
    ChargeRow.id.is_(None),
)

# An output in a project: its scene (None for a reference image) and its slot key, such as "video/shot_02".
type OutputKey = tuple[int | None, str]


@dataclass
class Spent:
    """What's been spent on something: the calls whose cost is known, and how many calls aren't priced (the prices
    didn't say) or takes have no recorded cost (made before costs were recorded)."""

    cost: Decimal = Decimal(0)
    unpriced: int = 0
    unrecorded: int = 0

    def add(self, other: "Spent") -> "Spent":
        self.cost += other.cost
        self.unpriced += other.unpriced
        self.unrecorded += other.unrecorded
        return self


@dataclass(frozen=True)
class TakesPerOutput:
    """How many takes a user made of a step's outputs, over how many outputs."""

    takes: int
    outputs: int

    @property
    def average(self) -> float:
        return self.takes / self.outputs if self.outputs else 1.0


@dataclass
class ProjectSpending:
    total: Spent = field(default_factory=Spent)
    by_output: dict[OutputKey, Spent] = field(default_factory=dict)


class Ledger:
    def __init__(self, sessions: sessionmaker[Session], prices: PriceSource) -> None:
        self.sessions = sessions
        # Where the prices in use come from: they can change while the process runs (the settings page).
        self.prices = prices

    # Recording

    def record(
        self,
        calls: Iterable[Call],
        *,
        user_id: int | None,
        project_id: str | None,
        kind: ChargeKind,
        step: str | None = None,
        target: Target | None = None,
        take: int | None = None,
    ) -> list[Priced]:
        """Record calls made for one purpose (a take of an output, a suggestion), pricing each; returns their costs.
        take is the take they made, None when it wasn't made or saved. A call refused for a rate limit
        before anything was made cost nothing, whether or not its model has a price."""
        calls = list(calls)
        if not calls:
            return []
        prices = self.prices.current_prices()
        priced = [
            Priced(Decimal(0)) if call.refusal is not None else prices.cost(call.model, call.usage) for call in calls
        ]
        with self.sessions.begin() as session:
            slot_id = None
            if project_id is not None and step is not None and target is not None:
                slot_id = session.scalar(select(SlotRow.id).where(target_matches(SlotRow, project_id, step, target)))
            for call, price in zip(calls, priced, strict=True):
                session.add(ChargeRow(
                    user_id=user_id,
                    project_id=project_id,
                    slot_id=slot_id,
                    step=step,
                    take=take if call.ok else None,
                    kind=kind,
                    model=str(call.model),
                    usage=call.usage,
                    cost=price.cost,
                    succeeded=call.ok,
                ))
        return priced

    # Spending

    def take_costs(self, project_id: str, step: str, target: Target) -> dict[int, Decimal | None]:
        """What each take of an output cost (None for a call without a price), for takes with recorded calls."""
        with self.sessions() as session:
            query = (
                select(ChargeRow.take, func.sum(ChargeRow.cost), func.count().filter(ChargeRow.cost.is_(None)))
                .join(SlotRow, SlotRow.id == ChargeRow.slot_id)
                .where(target_matches(SlotRow, project_id, step, target), ChargeRow.take.is_not(None))
                .group_by(ChargeRow.take)
            )
            return {
                take: None if unpriced else (cost or Decimal(0))
                for take, cost, unpriced in session.execute(query)
                if take is not None
            }

    def project_spending(self, project_id: str) -> ProjectSpending:
        """Everything spent on a project, in all and by output (by scene and slot key)."""
        spending = ProjectSpending()
        with self.sessions() as session:
            total = session.execute(
                select(func.coalesce(func.sum(ChargeRow.cost), 0), func.count().filter(ChargeRow.cost.is_(None)))
                .where(ChargeRow.project_id == project_id)
            ).one()
            spending.total = Spent(total[0] or Decimal(0), total[1])
            by_slot = session.execute(
                select(SlotRow, func.coalesce(func.sum(ChargeRow.cost), 0),
                       func.count().filter(ChargeRow.cost.is_(None)))
                .join(ChargeRow, ChargeRow.slot_id == SlotRow.id)
                .where(SlotRow.project_id == project_id)
                .group_by(SlotRow.id)
            )
            for row, cost, unpriced in by_slot:
                spending.by_output[(row.scene_number, slot_key_of(row))] = Spent(cost or Decimal(0), unpriced)
            unrecorded = session.execute(
                select(SlotRow, func.count())
                .join(TakeRow, TakeRow.slot_id == SlotRow.id)
                .outerjoin(ChargeRow, and_(ChargeRow.slot_id == SlotRow.id, ChargeRow.take == TakeRow.number))
                .where(SlotRow.project_id == project_id, *UNRECORDED)
                .group_by(SlotRow.id)
            )
            for row, count in unrecorded:
                key = (row.scene_number, slot_key_of(row))
                spending.by_output.setdefault(key, Spent()).unrecorded = count
                spending.total.unrecorded += count
        return spending

    def spent_on(self, project_ids: Collection[str]) -> dict[str, Spent]:
        """What was spent on each of these projects in all, which is each one's project_spending without its outputs:
        for a list of projects, so asked at once."""
        spent = {project_id: Spent() for project_id in project_ids}
        with self.sessions() as session:
            charged = session.execute(
                select(ChargeRow.project_id, func.coalesce(func.sum(ChargeRow.cost), 0),
                       func.count().filter(ChargeRow.cost.is_(None)))
                .where(ChargeRow.project_id.in_(project_ids))
                .group_by(ChargeRow.project_id)
            )
            for project_id, cost, unpriced in charged:
                if project_id is not None:
                    spent[project_id] = Spent(cost or Decimal(0), unpriced)
            unrecorded = session.execute(
                select(SlotRow.project_id, func.count())
                .join(TakeRow, TakeRow.slot_id == SlotRow.id)
                .outerjoin(ChargeRow, and_(ChargeRow.slot_id == SlotRow.id, ChargeRow.take == TakeRow.number))
                .where(SlotRow.project_id.in_(project_ids), *UNRECORDED)
                .group_by(SlotRow.project_id)
            )
            for project_id, count in unrecorded:
                spent[project_id].unrecorded = count
        return spent

    # How a user works

    def takes_per_output(self, user_id: int | None) -> dict[str, TakesPerOutput]:
        """By step, how many takes the user made of its outputs, over how many outputs. Only calls that made a take
        count, and none of fake models' (the mock)."""
        fake = self.prices.current_prices().fake_platforms() or {""}
        with self.sessions() as session:
            query = (
                select(ChargeRow.step, func.count(), func.count(ChargeRow.slot_id.distinct()))
                .where(
                    ChargeRow.user_id.is_not_distinct_from(user_id),
                    ChargeRow.kind.in_(TAKE_KINDS),
                    ChargeRow.take.is_not(None),
                    ChargeRow.slot_id.is_not(None),
                    ChargeRow.step.is_not(None),
                    func.split_part(ChargeRow.model, "/", 1).not_in(fake),
                )
                .group_by(ChargeRow.step)
            )
            return {
                step: TakesPerOutput(takes, outputs)
                for step, takes, outputs in session.execute(query)
                if step is not None
            }

    def typical_usage(self, user_id: int | None) -> dict[tuple[str, str], Usage]:
        """By step and model ("platform/id"), the average of each meter over the user's successful calls."""
        query = text(
            "SELECT c.step, c.model, u.key, avg(u.value::numeric) "
            "FROM charges c CROSS JOIN LATERAL jsonb_each_text(c.usage) AS u "
            "WHERE c.user_id IS NOT DISTINCT FROM :user_id AND c.succeeded AND c.step IS NOT NULL "
            "GROUP BY c.step, c.model, u.key"
        )
        usage: dict[tuple[str, str], Usage] = defaultdict(dict)
        with self.sessions() as session:
            for step, model, meter, average in session.execute(query, {"user_id": user_id}):
                usage[(step, model)][meter] = float(average)
        return dict(usage)
