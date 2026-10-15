"""Saves projects as plain files, so outputs can also be viewed and edited directly on disk.

    <root>/<project>/project.json
    <root>/<project>/assets/<kind>/<asset_id>/<step>/take_01.png
    <root>/<project>/scenes/001/scene.json
    <root>/<project>/scenes/001/<step>/take_01.json
    <root>/<project>/scenes/001/shots/<shot_id>/<step>/take_01.mp4
"""

import hashlib
from pathlib import Path

from server.paths import PROJECTS_DIR
from server.production.models import Project, SceneState, Slot, Take, TakeSource
from server.production.target import Target


class ProjectNotFoundError(LookupError):
    pass


class SceneNotFoundError(LookupError):
    pass


class ProjectStore:
    def __init__(self, root: Path = PROJECTS_DIR) -> None:
        self.root = Path(root)
        # File hashes keyed by path, reused while the file's modification time and size are unchanged.
        self._hashes: dict[Path, tuple[int, int, str]] = {}

    # Projects

    def project_dir(self, project_id: str) -> Path:
        return self.root / project_id

    def project_exists(self, project_id: str) -> bool:
        return (self.project_dir(project_id) / "project.json").is_file()

    def project_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(path.parent.name for path in self.root.glob("*/project.json"))

    def save_project(self, project: Project) -> None:
        _write_text(self.project_dir(project.id) / "project.json", project.model_dump_json(indent=2))

    def load_project(self, project_id: str) -> Project:
        path = self.project_dir(project_id) / "project.json"
        if not path.is_file():
            raise ProjectNotFoundError(f"No project {project_id!r}")
        return Project.model_validate_json(path.read_text())

    # Scenes

    def scene_dir(self, project_id: str, number: int) -> Path:
        return self.project_dir(project_id) / "scenes" / f"{number:03d}"

    def scene_numbers(self, project_id: str) -> list[int]:
        scenes_dir = self.project_dir(project_id) / "scenes"
        if not scenes_dir.is_dir():
            return []
        return sorted(int(path.parent.name) for path in scenes_dir.glob("*/scene.json"))

    def save_scene(self, project_id: str, scene: SceneState) -> None:
        _write_text(self.scene_dir(project_id, scene.number) / "scene.json", scene.model_dump_json(indent=2))

    def load_scene(self, project_id: str, number: int) -> SceneState:
        path = self.scene_dir(project_id, number) / "scene.json"
        if not path.is_file():
            raise SceneNotFoundError(f"Project {project_id!r} has no scene {number}")
        return SceneState.model_validate_json(path.read_text())

    # Takes

    def slot_dir(self, project_id: str, step_name: str, target: Target) -> Path:
        if target.is_asset:
            return self.project_dir(project_id) / "assets" / target.asset_kind / target.asset_id / step_name
        scene_dir = self.scene_dir(project_id, target.scene)
        if target.shot is not None:
            return scene_dir / "shots" / target.shot / step_name
        return scene_dir / step_name

    def take_path(self, project_id: str, step_name: str, target: Target, take: Take) -> Path:
        return self.slot_dir(project_id, step_name, target) / take.file

    def add_take(
        self,
        project_id: str,
        step_name: str,
        target: Target,
        slot: Slot,
        data: bytes,
        extension: str,
        *,
        input_hash: str,
        prompt: str = "",
        source: TakeSource = "generated",
        duration_seconds: float | None = None,
    ) -> Take:
        """Write a new take's file, add it to the slot and select it. The caller saves the slot's owner."""
        number = max((take.number for take in slot.takes), default=0) + 1
        take = Take(
            number=number,
            file=f"take_{number:02d}{extension}",
            input_hash=input_hash,
            prompt=prompt,
            source=source,
            duration_seconds=duration_seconds,
        )
        path = self.take_path(project_id, step_name, target, take)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        slot.takes.append(take)
        slot.selected = number
        slot.skipped_hash = None
        slot.error = None
        return take

    def file_hash(self, path: Path) -> str:
        """SHA-256 of a file's content; hand edits are picked up because they change its modification time."""
        stat = path.stat()
        cached = self._hashes.get(path)
        if cached and cached[:2] == (stat.st_mtime_ns, stat.st_size):
            return cached[2]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self._hashes[path] = (stat.st_mtime_ns, stat.st_size, digest)
        return digest


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
