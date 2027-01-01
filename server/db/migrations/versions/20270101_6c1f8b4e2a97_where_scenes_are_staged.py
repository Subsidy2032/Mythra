"""where scenes are staged

- slots.settings of a staging say whether its scene is staged at its place ({"needed": true} or false), as a scene is
  staged at each of its places now, where it was staged at one. Written down for every place that has pictures, as it's
  drawn now, so nothing that's finished goes out of date, and a scene halfway through being staged goes on: true where
  the scene is staged, the location most of its shots with a keyframe of their own are at, of those whose set isn't
  turned off; false at the others. The user turns one of those on from its card.
- A staging in use at a place where it's false is skipped, as turning it off skips it: it's the one in use again once
  the place is turned on.

What was said before this ran stays. Nothing is written for a place none of whose shots has a keyframe in use (it's staged once it has a set), for one whose
set is turned off, nor in a project that isn't staged in 3D, whose pictures say how they were drawn once it is. Scenes
and projects in the trash are gone through too.

Revision ID: 6c1f8b4e2a97
Revises: 3b7d9e1c5a28
Create Date: 2027-01-01 18:00:00.000000
"""

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = '6c1f8b4e2a97'
down_revision: str | None = '3b7d9e1c5a28'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# What an output that isn't needed records (StepContext.plan_hash of a plan with nothing but a reason to skip).
SKIPPED = hashlib.sha256(
    json.dumps({"prompt": "", "params": {}, "skip": True, "files": {}}, sort_keys=True).encode()).hexdigest()


def upgrade() -> None:
    _ensure_nothing_runs()
    scenes = _rows(
        "SELECT slots.project_id AS project, slots.scene_number AS scene, takes.content FROM slots "
        "JOIN projects ON projects.id = slots.project_id "
        "JOIN takes ON takes.slot_id = slots.id AND takes.number = slots.selected "
        "WHERE slots.step = 'script' AND slots.scene_number IS NOT NULL AND takes.content IS NOT NULL "
        "AND projects.workflow_choices ->> 'staging' = 'three_d' ORDER BY slots.id")
    for project, scene, script in scenes:
        needed = {row.id for row in _rows(
            "SELECT id FROM locations WHERE project_id = :project AND id NOT IN (SELECT asset_id FROM slots "
            "WHERE project_id = :project AND step = 'set' AND asset_id IS NOT NULL "
            "AND settings @> '{\"needed\": false}')", project=project)}
        drawn = [(shot.get("id"), shot.get("location")) for shot in script.get("shots") or []
                 if shot.get("keyframe", True) and not shot.get("crop") and shot.get("location") in needed]
        if not drawn:
            continue
        [(staged_at, _)] = Counter(location for _, location in drawn).most_common(1)
        pictured = {row.shot for row in _rows(
            "SELECT shot FROM slots WHERE project_id = :project AND scene_number = :scene AND step = 'keyframe' "
            "AND selected IS NOT NULL", project=project, scene=scene)}
        for location in dict.fromkeys(location for shot, location in drawn if shot in pictured):
            _write(project, scene, location, location == staged_at)


def _write(project: str, scene: int, location: str, staged: bool) -> None:
    """Write down whether a scene is staged at a location, in the slot of its staging there, made if there's none."""
    place = {"project": project, "scene": scene, "location": location}
    _run("INSERT INTO slots (project_id, scene_number, step, asset_kind, asset_id) "
         "VALUES (:project, :scene, 'staging', 'location', :location) ON CONFLICT DO NOTHING", **place)
    of_it = ("WHERE project_id = :project AND scene_number = :scene AND step = 'staging' "
             "AND asset_kind = 'location' AND asset_id = :location")
    written = _rows(f"UPDATE slots SET settings = CAST(:settings AS jsonb) {of_it} AND NOT settings ? 'needed' "
                    "RETURNING id", settings=json.dumps({"needed": staged}), **place)
    if written and not staged:
        _run("UPDATE slots SET selected_before_skip = coalesce(selected, selected_before_skip), selected = NULL, "
             f"skipped_hash = :skipped, error = NULL {of_it}", skipped=SKIPPED, **place)


def downgrade() -> None:
    _ensure_nothing_runs()
    # A scene is staged at one place again, whatever was said of the others, whose stagings stay as they were in use.
    stagings = "step = 'staging' AND scene_number IS NOT NULL"
    _run(f"UPDATE slots SET selected = selected_before_skip WHERE {stagings} AND selected IS NULL "
         "AND skipped_hash IS NOT NULL")
    _run(f"UPDATE slots SET settings = '{{}}', skipped_hash = NULL, selected_before_skip = NULL WHERE {stagings}")
    _run(f"DELETE FROM slots WHERE {stagings} AND seed IS NULL AND error IS NULL "
         "AND NOT EXISTS (SELECT 1 FROM takes WHERE takes.slot_id = slots.id) "
         "AND NOT EXISTS (SELECT 1 FROM charges WHERE charges.slot_id = slots.id)")


def _ensure_nothing_runs() -> None:
    """Stops the migration while a worker is making something in a project that's staged in 3D, or was, as 3b7d9e1c5a28
    does: it would go on with the code from before, and save a staging without what's written down here. One that hasn't
    been heard of for some time has stopped (a worker says every half minute that it's there)."""
    if _rows("SELECT 1 FROM jobs WHERE status = 'running' AND heartbeat_at > now() - interval '2 minutes' "
             "AND project_id IN (SELECT id FROM projects WHERE workflow_choices ->> 'staging' = 'three_d' "
             "UNION SELECT project_id FROM slots WHERE step = 'staging') LIMIT 1"):
        raise RuntimeError(
            "A worker is making something in a project that's staged in 3D. Stop the API and the worker first (docker "
            "compose stop api worker, which lets it finish), then run the migrations again. If it has stopped already, "
            "without finishing, they run two minutes after that.")


def _rows(query: str, **values: Any) -> Sequence[sa.Row]:
    return op.get_bind().execute(sa.text(query), values).all()


def _run(statement: str, **values: Any) -> None:
    op.get_bind().execute(sa.text(statement), values)
