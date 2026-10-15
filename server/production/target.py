"""What a step produces output for: a whole scene, one shot of a scene, or a bible asset."""

from dataclasses import dataclass

from server.production.models import AssetKind


@dataclass(frozen=True)
class Target:
    scene: int | None = None
    shot: str | None = None
    asset_kind: AssetKind | None = None
    asset_id: str | None = None

    @classmethod
    def for_scene(cls, scene: int) -> "Target":
        return cls(scene=scene)

    @classmethod
    def for_shot(cls, scene: int, shot: str) -> "Target":
        return cls(scene=scene, shot=shot)

    @classmethod
    def for_asset(cls, kind: AssetKind, asset_id: str) -> "Target":
        return cls(asset_kind=kind, asset_id=asset_id)

    @property
    def is_asset(self) -> bool:
        return self.asset_kind is not None

    def slot_key(self, step_name: str) -> str:
        """Key of this target's slot, in the scene's slots or, for assets, the project's asset slots."""
        if self.is_asset:
            return f"{step_name}/{self.asset_kind}/{self.asset_id}"
        if self.shot is not None:
            return f"{step_name}/{self.shot}"
        return step_name

    def describe(self) -> str:
        if self.is_asset:
            return f"{self.asset_kind} {self.asset_id}"
        if self.shot is not None:
            return f"scene {self.scene} {self.shot}"
        return f"scene {self.scene}"
