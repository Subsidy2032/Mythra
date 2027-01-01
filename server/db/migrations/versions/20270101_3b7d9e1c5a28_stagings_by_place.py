"""stagings by place

- slots: a scene's staging belongs to the place it's of (asset_kind 'location', asset_id the location's ID), where there
  was one for the scene whatever place it was staged at. A scene's slot goes to the place of its take in use, and the
  takes it has of other places to slots of their own, with their numbers and what they cost, none of them in use; so a
  scene staged at one of them again can go back to one. A seed the person set is every one's.
- A slot without takes, which has what a run failed for or a seed, goes to the place the scene is staged at, or last
  was; without any, it's deleted.
- takes.inputs: a staging made by changing another names it by its place ("staging/location/bar").
- jobs: a change of a staging's take says its place.

Stagings' input hashes stay as they are: no staging goes out of date, nor what's drawn from it at the place the scene is
staged at. Plates and keyframes drawn at a place that the scene has left since are out of date at once, which a run
would have found before too.

Revision ID: 3b7d9e1c5a28
Revises: 7e2c5a9d1b84
Create Date: 2027-01-01 12:00:00.000000
"""

import json
from collections import Counter
from collections.abc import Sequence
from itertools import groupby
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = '3b7d9e1c5a28'
down_revision: str | None = '7e2c5a9d1b84'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OF_A_SCENE = "step = 'staging' AND scene_number IS NOT NULL"


def upgrade() -> None:
    _ensure_nothing_runs()
    # Newer code that ran before this did may have staged a scene again, at its place.
    for (project, scene), slots in _by_scene():
        if {None} < {slot.asset_id for slot in slots}:
            _merge(project, scene, slots)
    for slot in _rows(f"SELECT * FROM slots WHERE {OF_A_SCENE} AND asset_id IS NULL ORDER BY id"):
        takes = _rows("SELECT number, content ->> 'location' AS location FROM takes WHERE slot_id = :slot "
                      "ORDER BY number", slot=slot.id)
        # A take that doesn't say where it is (none was ever saved so) stays with the ones in use.
        place_of = {take.number: take.location for take in takes if take.location}
        staged_at = _staged_at(slot.project_id, slot.scene_number)
        place = (place_of.get(slot.selected) or place_of.get(slot.selected_before_skip)
                 or next(reversed(place_of.values()), None) or staged_at)
        if place is None:
            if not takes:
                _run("DELETE FROM slots WHERE id = :slot", slot=slot.id)
            continue
        _run("UPDATE slots SET asset_kind = 'location', asset_id = :place WHERE id = :slot", place=place, slot=slot.id)

        others = [each for each in dict.fromkeys(place_of.values()) if each != place]
        if staged_at not in (None, place, *others) and (slot.seed is not None or slot.error is not None):
            others.append(staged_at)
        for other in others:
            [new] = _rows(
                "INSERT INTO slots (project_id, scene_number, step, asset_kind, asset_id, seed, settings) "
                "SELECT project_id, scene_number, step, 'location', :place, seed, settings FROM slots WHERE id = :slot "
                "RETURNING id", place=other, slot=slot.id)
            for number in [number for number, at in place_of.items() if at == other]:
                _run("UPDATE takes SET slot_id = :new WHERE slot_id = :slot AND number = :number",
                     new=new.id, slot=slot.id, number=number)
                _run("UPDATE charges SET slot_id = :new WHERE slot_id = :slot AND take = :number",
                     new=new.id, slot=slot.id, number=number)
            if other == staged_at:
                # What the last run failed for is about where the scene is staged now.
                _run("UPDATE slots SET error = :error WHERE id = :new", error=slot.error, new=new.id)
                _run("UPDATE slots SET error = NULL WHERE id = :slot", slot=slot.id)

        _rename_inputs(slot.project_id, slot.scene_number, lambda output, take, place=place, place_of=place_of: (
            (f"staging/location/{place_of.get(take, place)}", take) if output == "staging" else None))
        for job in _rows("SELECT id, params FROM jobs WHERE project_id = :project AND scene_number = :scene "
                         "AND step = 'staging' AND kind = 'change_take'",
                         project=slot.project_id, scene=slot.scene_number):
            _run("UPDATE jobs SET asset_kind = 'location', asset_id = :place WHERE id = :job",
                 place=place_of.get(job.params.get("take"), place), job=job.id)


def downgrade() -> None:
    # A scene has one staging again, in use where it's staged if it has one there. The takes of its other places are
    # among its own, as they were, with new numbers where two places have one of the same. Of seeds that differ, only
    # one can be kept: that of where the scene is staged.
    _ensure_nothing_runs()
    for (project, scene), slots in _by_scene():
        _merge(project, scene, slots)

    # What's kept of jobs names an output of a place as it did one of the scene.
    for job in _rows("SELECT id, params, progress, waiting, failure FROM jobs WHERE scene_number IS NOT NULL AND "
                     "(asset_id IS NOT NULL OR params ? 'only' OR progress @> '[{\"step\": \"staging\"}]' "
                     "OR waiting @> '[{\"step\": \"staging\"}]' OR failure @> '{\"step\": \"staging\"}')"):
        params = dict(job.params)
        if params.get("only"):
            params["only"] = {**params["only"], "outputs": [
                {name: value for name, value in each.items() if name != "location"}
                for each in params["only"]["outputs"]]}
        _run("UPDATE jobs SET asset_kind = NULL, asset_id = NULL, params = CAST(:params AS jsonb), "
             "progress = CAST(:progress AS jsonb), waiting = CAST(:waiting AS jsonb), "
             "failure = CAST(:failure AS jsonb) WHERE id = :job", job=job.id, params=json.dumps(params),
             progress=json.dumps([_of_the_scene(each) for each in job.progress]),
             waiting=json.dumps([_of_the_scene(each) for each in job.waiting]),
             failure=None if job.failure is None else json.dumps(_of_the_scene(job.failure)))


def _ensure_nothing_runs() -> None:
    """Stops the migration while a worker is making something in a project that's staged in 3D, or was: it would go on with
    the code from before, and save a staging where the code from after doesn't look. One that hasn't been heard of for
    some time has stopped (a worker says every half minute that it's there)."""
    if _rows("SELECT 1 FROM jobs WHERE status = 'running' AND heartbeat_at > now() - interval '2 minutes' "
             "AND project_id IN (SELECT id FROM projects WHERE workflow_choices ->> 'staging' = 'three_d' "
             "UNION SELECT project_id FROM slots WHERE step = 'staging') LIMIT 1"):
        raise RuntimeError(
            "A worker is making something in a project that's staged in 3D. Stop the API and the worker first (docker "
            "compose stop api worker, which lets it finish), then run the migrations again. If it has stopped already, "
            "without finishing, they run two minutes after that.")


def _by_scene() -> list[tuple[tuple[str, int], list[sa.Row]]]:
    """Every scene's staging slots, by its project and number; made: when the take in use was."""
    rows = _rows(
        "SELECT *, (SELECT coalesce(extract(epoch FROM max(created_at)), 0) FROM takes "
        "WHERE slot_id = slots.id AND number = slots.selected) AS made "
        f"FROM slots WHERE {OF_A_SCENE} ORDER BY project_id, scene_number, id"
    )
    return [(scene, list(slots)) for scene, slots in groupby(rows, lambda row: (row.project_id, row.scene_number))]


def _merge(project: str, scene: int, slots: Sequence[sa.Row]) -> None:
    """Puts all the takes of a scene's stagings into one slot of the scene's own. Takes of two that have the same number
    get numbers of their own, which what names them follows."""
    staged_at = _staged_at(project, scene)
    here = next((slot for slot in slots if slot.asset_id == staged_at), None)
    kept = max(slots, key=lambda slot: (slot.selected is not None, slot is here, slot.made, -slot.id))
    numbers = {slot.id: _numbers(slot.id) for slot in slots}
    taken = set(numbers[kept.id])
    # By place, what each take's number becomes.
    renumbered = {kept.asset_id: {number: number for number in numbers[kept.id]}}
    for slot in slots:
        if slot is kept:
            continue
        renumbered[slot.asset_id] = {}
        for number in numbers[slot.id]:
            new = number if number not in taken else max(taken.union(*numbers.values())) + 1
            taken.add(new)
            renumbered[slot.asset_id][number] = new
            moved = {"kept": kept.id, "slot": slot.id, "number": number, "new": new}
            _run("UPDATE takes SET slot_id = :kept, number = :new WHERE slot_id = :slot AND number = :number",
                 **moved)
            _run("UPDATE charges SET slot_id = :kept, take = :new WHERE slot_id = :slot AND take = :number",
                 **moved)
        # Calls that made no take.
        _run("UPDATE charges SET slot_id = :kept, take = NULL WHERE slot_id = :slot", kept=kept.id, slot=slot.id)
        _run("DELETE FROM slots WHERE id = :slot", slot=slot.id)
    _run("UPDATE slots SET asset_kind = NULL, asset_id = NULL WHERE id = :slot", slot=kept.id)
    if here is not None and here is not kept:
        # The staging in use is of another place, so it's out of date whatever its seed is.
        _run("UPDATE slots SET seed = :seed, error = :error WHERE id = :slot", slot=kept.id,
             seed=kept.seed if here.seed is None else here.seed, error=here.error)

    def unplaced(output: str, take: int) -> tuple[str, int] | None:
        step, _, place = output.partition("/location/")
        return (step, renumbered.get(place or None, {}).get(take, take)) if step == "staging" else None

    _rename_inputs(project, scene, unplaced)
    for job in _rows("SELECT id, asset_id, params FROM jobs WHERE project_id = :project AND scene_number = :scene "
                     "AND kind = 'change_take' AND step = 'staging'", project=project, scene=scene):
        take = job.params.get("take")
        params = {**job.params, "take": renumbered.get(job.asset_id, {}).get(take, take)}
        _run("UPDATE jobs SET params = CAST(:params AS jsonb) WHERE id = :job", params=json.dumps(params),
             job=job.id)


def _rows(query: str, **values: Any) -> Sequence[sa.Row]:
    return op.get_bind().execute(sa.text(query), values).all()


def _run(statement: str, **values: Any) -> None:
    op.get_bind().execute(sa.text(statement), values)


def _numbers(slot: int) -> list[int]:
    """The numbers of a slot's takes, in the order they were made."""
    return [take.number for take in _rows("SELECT number FROM takes WHERE slot_id = :slot ORDER BY created_at, number",
                                          slot=slot)]


def _staged_at(project: str, scene: int) -> str | None:
    """Where a scene is staged, as the staging step decides it: the location most of its shots with a keyframe of their
    own are at, of those whose set isn't turned off. With its set turned off, where it would be without that; and when
    none of the script's shots is at a location any more, where it was with the script before it."""
    locations = {row.id for row in _rows("SELECT id FROM locations WHERE project_id = :project", project=project)}
    off = {row.asset_id for row in _rows(
        "SELECT asset_id FROM slots WHERE project_id = :project AND step = 'set' AND settings @> '{\"needed\": false}'",
        project=project)}
    scripts = _rows("SELECT content FROM takes JOIN slots ON slots.id = slot_id WHERE project_id = :project "
                    "AND scene_number = :scene AND step = 'script' AND content IS NOT NULL "
                    "ORDER BY number = selected DESC NULLS LAST, number DESC", project=project, scene=scene)
    for script in scripts:
        at = [shot.get("location") for shot in script.content.get("shots") or []
              if shot.get("keyframe", True) and not shot.get("crop")]
        for needed in (locations - off, locations):
            counted = Counter(each for each in at if each in needed)
            if counted:
                return counted.most_common(1)[0][0]
    return None


def _rename_inputs(project: str, scene: int, renamed) -> None:
    """Have a scene's stagings name the stagings they were made from as renamed says, given each output and take."""
    for take in _rows(f"SELECT slot_id, number, inputs FROM takes JOIN slots ON slots.id = slot_id WHERE {OF_A_SCENE} "
                      "AND project_id = :project AND scene_number = :scene AND inputs IS NOT NULL",
                      project=project, scene=scene):
        inputs = []
        for each in take.inputs:
            output, number = renamed(each["output"], each["take"]) or (each["output"], each["take"])
            inputs.append({**each, "output": output, "take": number})
        if inputs != take.inputs:
            _run("UPDATE takes SET inputs = CAST(:inputs AS jsonb) WHERE slot_id = :slot AND number = :number",
                 inputs=json.dumps(inputs), slot=take.slot_id, number=take.number)


def _of_the_scene(output: dict) -> dict:
    """What a scene's job keeps of an output, without the place of the scene it's of."""
    if output.get("scene") is None:
        return output
    return {name: value for name, value in output.items() if name not in ("asset_kind", "asset_id")}
