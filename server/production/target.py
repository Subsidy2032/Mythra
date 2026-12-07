"""What a step produces output for: a whole scene, one shot, one sound effect in a shot, or a bible asset."""

from dataclasses import dataclass

from server.production.models import AssetKind, asset_kind, required
from server.production.names import names


@dataclass(frozen=True)
class Target:
    scene: int | None = None
    shot: str | None = None
    effect: str | None = None
    asset_kind: AssetKind | None = None
    asset_id: str | None = None
    # One of an asset's extra images; None for its main image.
    image: str | None = None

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
    def for_asset(cls, kind: AssetKind, asset_id: str, image: str | None = None) -> "Target":
        return cls(asset_kind=kind, asset_id=asset_id, image=image)

    @property
    def is_asset(self) -> bool:
        return self.asset_kind is not None

    # The fields a step's scope guarantees its targets, raising ValueError for a target without them.

    @property
    def scene_number(self) -> int:
        return required(self.scene, f"{self.describe()} isn't in a scene")

    @property
    def shot_id(self) -> str:
        return required(self.shot, f"{self.describe()} isn't a shot")

    @property
    def effect_id(self) -> str:
        return required(self.effect, f"{self.describe()} isn't a sound effect")

    @property
    def asset_ref(self) -> tuple[AssetKind, str]:
        """The asset's kind and ID."""
        message = f"{self.describe()} isn't an asset"
        return required(self.asset_kind, message), required(self.asset_id, message)

    def slot_key(self, step_name: str) -> str:
        """Key of this target's slot, in the scene's slots or, for assets, the project's asset slots."""
        if self.is_asset:
            # The main image's key is the one assets had before they had extra images.
            if self.image is None:
                return f"{step_name}/{self.asset_kind}/{self.asset_id}"
            return f"{step_name}/{self.asset_kind}/{self.asset_id}/{self.image}"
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
            kind, asset_id, *image = rest
            return step_name, cls.for_asset(asset_kind(kind), asset_id, image[0] if image else None)
        if len(rest) == 2:
            return step_name, cls.for_effect(scene, rest[0], rest[1])
        if rest:
            return step_name, cls.for_shot(scene, rest[0])
        return step_name, cls.for_scene(scene)

    def describe(self) -> str:
        """Such as "scene 1 shot_02", with what the current project's workflow calls a scene (see names.py): by the
        scene's number and the shot's and effect's IDs, for logs. Messages for people name it as they number it, by
        places (StepContext.describe)."""
        if self.is_asset:
            image = "" if self.image is None else f" image {self.image}"
            return f"{self.asset_kind} {self.asset_id}{image}"
        scene = f"{names().scene} {self.scene}"
        if self.effect is not None:
            return f"{scene} {self.shot} {self.effect}"
        if self.shot is not None:
            return f"{scene} {self.shot}"
        return scene
