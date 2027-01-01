"""What a step produces output for: a whole scene, one of its places, one shot, one sound effect in a shot, a bible
asset, or the project itself (the whole film)."""

from dataclasses import dataclass
from typing import get_args

from server.production.models import AssetKind, Project, asset_kind, required
from server.production.names import names

# What the slot key of an output of one of a scene's places has after its step, before the place's ID
# ("staging/location/bar"). So no shot has it for its ID (prepare_script).
PLACE: AssetKind = "location"


@dataclass(frozen=True)
class Target:
    scene: int | None = None
    shot: str | None = None
    effect: str | None = None
    # With a scene, the place of the scene that the output is of (its location in the bible); without, a bible asset.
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
    def for_place(cls, scene: int, location: str) -> "Target":
        """A scene at one of its places, such as its staging there."""
        return cls(scene=scene, asset_kind=PLACE, asset_id=location)

    @classmethod
    def for_asset(cls, kind: AssetKind, asset_id: str, image: str | None = None) -> "Target":
        return cls(asset_kind=kind, asset_id=asset_id, image=image)

    @classmethod
    def for_project(cls) -> "Target":
        """The project as a whole, such as the film its scenes make together: in no scene, and no asset."""
        return cls()

    @property
    def is_asset(self) -> bool:
        """Whether it's of the bible itself, which every scene uses, and not of a scene's place."""
        return self.asset_kind is not None and self.scene is None

    @property
    def location(self) -> str | None:
        """The place of the scene that it's of, by its location's ID, or None for anything else."""
        return None if self.scene is None else self.asset_id

    @property
    def is_project(self) -> bool:
        return self == Target()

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
    def location_id(self) -> str:
        return required(self.location, f"{self.describe()} isn't one of a {names().scene}'s places")

    @property
    def asset_ref(self) -> tuple[AssetKind, str]:
        """The asset's kind and ID."""
        message = f"{self.describe()} isn't an asset"
        return required(self.asset_kind, message), required(self.asset_id, message)

    def slot_key(self, step_name: str) -> str:
        """Key of this target's slot, in the scene's slots or, for assets and the project's own outputs, the project's
        slots: the step's name alone for a scene's or the project's own output."""
        if self.asset_kind is not None:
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
        """Step name and target of a slot key; asset slots and the project's own belong to the project, so they have no
        scene."""
        step_name, *rest = key.split("/")
        if scene is None:
            if not rest:
                return step_name, cls.for_project()
            kind, asset_id, *image = rest
            return step_name, cls.for_asset(asset_kind(kind), asset_id, image[0] if image else None)
        if len(rest) == 2 and rest[0] == PLACE:
            return step_name, cls.for_place(scene, rest[1])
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
        if self.scene is None:
            return f"the whole {names().project}"
        scene = f"{names().scene} {self.scene}"
        if self.location is not None:
            return f"{scene} {PLACE} {self.location}"
        if self.effect is not None:
            return f"{scene} {self.shot} {self.effect}"
        if self.shot is not None:
            return f"{scene} {self.shot}"
        return scene


@dataclass(frozen=True)
class Action:
    """One output: a step and its target, as a run makes it, a job asks for it and a status lists it."""

    step: str
    target: Target


def asset_target(project: Project, kind: AssetKind, asset_id: str, image: str | None = None) -> Target:
    """The target of one of a bible entry's reference images (its main one, or with image, an extra one), raising
    ValueError for an entry the bible doesn't have and LookupError for an image the entry doesn't have."""
    entry = project.asset(kind, asset_id)
    if entry is None:
        raise ValueError(f"No {kind} {asset_id!r} in the bible")
    if image is not None and entry.extra_image(image) is None:
        raise LookupError(f"{entry.name} has no image {image!r}")
    return Target.for_asset(kind, asset_id, image)


def bible_image_targets(project: Project) -> list[Target]:
    """Every reference image in the bible: each character's, then each location's and prop's, the main image before
    the extra ones."""
    return [
        Target.for_asset(kind, entry.id, image)
        for kind in get_args(AssetKind)
        for entry in project.entries(kind)
        for image in [None, *(extra.id for extra in entry.extra_images)]
    ]
