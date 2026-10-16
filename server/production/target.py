"""What a step produces output for: a whole scene, one shot, one sound effect in a shot, or a bible asset."""

from dataclasses import dataclass

from server.production.models import AssetKind


@dataclass(frozen=True)
class Target:
    scene: int | None = None
    shot: str | None = None
    effect: str | None = None
    asset_kind: AssetKind | None = None
    asset_id: str | None = None

    @classmethod
    def for_scene(cls, scene: int) -> "Target":
        return cls(scene=scene)

    @classmethod
    def for_shot(cls, scene: int, shot: str) -> "Target":
        return cls(scene=scene, shot=shot)

    @classmethod
    def for_effect(cls, scene: int, shot: str, effect: str) -> "Target":
        return cls(scene=scene, shot=shot, effect=effect)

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
        if self.effect is not None:
            return f"{step_name}/{self.shot}/{self.effect}"
        if self.shot is not None:
            return f"{step_name}/{self.shot}"
        return step_name

    @classmethod
    def from_slot_key(cls, key: str, scene: int | None) -> tuple[str, "Target"]:
        """Step name and target of a slot key; asset slots belong to the project, so they have no scene."""
        step_name, *rest = key.split("/")
        if scene is None:
            kind, asset_id = rest
            return step_name, cls.for_asset(kind, asset_id)
        if len(rest) == 2:
            return step_name, cls.for_effect(scene, rest[0], rest[1])
        if rest:
            return step_name, cls.for_shot(scene, rest[0])
        return step_name, cls.for_scene(scene)

    def describe(self) -> str:
        if self.is_asset:
            return f"{self.asset_kind} {self.asset_id}"
        if self.effect is not None:
            return f"scene {self.scene} {self.shot} {self.effect}"
        if self.shot is not None:
            return f"scene {self.scene} {self.shot}"
        return f"scene {self.scene}"
