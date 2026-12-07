"""edits by take

- scenes.editing: what's edited about a shot belongs to the video take it was made on, so another take plays as the
  script plans it. editing.shots goes from {shot: edit} to {shot: {video take: edit}}, under the shot's video take in
  use (for a lip-synced shot, the video take its lip sync was made from), and each effect's edit, removed or not, moves
  from editing.effects into its shot's edit. Edits of shots without a video take have nothing to belong to and are
  dropped. Downgrading keeps the edits of the video takes in use, without the line and effect times they move (those
  were the script's before).

Revision ID: 05a3a56f3fa9
Revises: 8f3a61c2d4e7
Create Date: 2026-12-06 12:00:00.000000
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '05a3a56f3fa9'
down_revision: str | None = '8f3a61c2d4e7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SHOT = ("trim_start_seconds", "trim_end_seconds", "line_gain_db")
_EFFECT = ("trim_start_seconds", "trim_end_seconds", "fade_out_seconds", "gain_db", "removed")


def _selected(connection, project_id: str, scene: int) -> dict[tuple[str, str | None], dict]:
    """The scene's selected takes, by (step, shot): each with its number, content and what it was made from."""
    rows = connection.execute(sa.text(
        "SELECT s.step, s.shot, s.settings, t.number, t.inputs, t.content FROM slots s "
        "JOIN takes t ON t.slot_id = s.id AND t.number = s.selected "
        "WHERE s.project_id = :project AND s.scene_number = :scene AND s.effect IS NULL"
    ), {"project": project_id, "scene": scene})
    return {
        (row.step, row.shot): {
            "number": row.number, "inputs": row.inputs or [], "settings": row.settings, "content": row.content,
        }
        for row in rows
    }


def _video_take(selected: dict, shot: str) -> int | None:
    """As clip_take in server/production/timing.py, for a shot whose lip sync isn't turned off."""
    lip_sync = selected.get(("lipsync", shot))
    if lip_sync and lip_sync["settings"].get("needed", True):
        made_from = next((each["take"] for each in lip_sync["inputs"] if each["output"] == f"video/{shot}"), None)
        if made_from is not None:
            return made_from
    video = selected.get(("video", shot))
    return video["number"] if video else None


def _shot_of_effects(selected: dict) -> dict[str, str]:
    """Each effect's shot, by effect ID, as the selected script has them."""
    script = (selected.get(("script", None)) or {}).get("content") or {}
    return {
        effect["id"]: shot["id"]
        for shot in script.get("shots", []) if shot.get("id")
        for effect in shot.get("sounds", []) if effect.get("id")
    }


def _scenes(connection):
    return connection.execute(sa.text("SELECT project_id, number, editing FROM scenes")).all()


def _save(connection, row, editing: dict) -> None:
    connection.execute(
        sa.text("UPDATE scenes SET editing = CAST(:editing AS jsonb) WHERE project_id = :project AND number = :number"),
        {"editing": json.dumps(editing), "project": row.project_id, "number": row.number},
    )


def upgrade() -> None:
    connection = op.get_bind()
    for row in _scenes(connection):
        editing = dict(row.editing or {})
        old_shots = editing.pop("shots", {})
        old_effects = editing.pop("effects", {})
        if not old_shots and not old_effects:
            # Nothing to move, but an empty editing.effects still goes, since Editing no longer has it.
            if "effects" in (row.editing or {}):
                _save(connection, row, editing)
            continue
        selected = _selected(connection, row.project_id, row.number)
        edits: dict[str, dict] = {
            shot: {key: edit[key] for key in _SHOT if edit.get(key)} for shot, edit in old_shots.items()
        }
        shot_of = _shot_of_effects(selected)
        for effect, edit in old_effects.items():
            kept = {key: edit[key] for key in _EFFECT if edit.get(key)}
            if kept and effect in shot_of:
                edits.setdefault(shot_of[effect], {}).setdefault("effects", {})[effect] = kept
        shots = {
            shot: {str(take): edit}
            for shot, edit in edits.items()
            if edit and (take := _video_take(selected, shot)) is not None
        }
        _save(connection, row, {**editing, **({"shots": shots} if shots else {})})


def downgrade() -> None:
    connection = op.get_bind()
    for row in _scenes(connection):
        editing = dict(row.editing or {})
        by_take = editing.pop("shots", {})
        if not by_take:
            continue
        selected = _selected(connection, row.project_id, row.number)
        shots: dict[str, dict] = {}
        effects: dict[str, dict] = {}
        for shot, takes in by_take.items():
            edit = takes.get(str(_video_take(selected, shot)))
            if edit is None:
                continue
            if kept := {key: edit[key] for key in _SHOT if edit.get(key)}:
                shots[shot] = kept
            for effect, effect_edit in edit.get("effects", {}).items():
                if kept := {key: effect_edit[key] for key in _EFFECT if effect_edit.get(key)}:
                    effects[effect] = kept
        _save(connection, row, {
            **editing,
            **({"shots": shots} if shots else {}),
            **({"effects": effects} if effects else {}),
        })
