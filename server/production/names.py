"""What the current project's workflow calls a project and a scene ("film" and "scene", "series" and "clip"), for the
messages the API gives about it: StepContext's names (a scene by its place, "scene 2, Shot 3"), Target.describe() and
the steps' and pipeline's messages read them from here.

The pipeline sets them when it loads a project (Pipeline._context), like the logging context, so code without the
project at hand (a target describing itself) still says them; each request and job runs in its own context.

    with_names(workflow.names)
    f"{names().capital_scene} {ctx.scene_place(number)} has no script yet"   # "Clip 2 has no script yet"
"""

from collections.abc import Sequence
from contextvars import ContextVar

from pydantic import Field

from server.production.models import Record


class Names(Record):
    """What the client and the API's messages call a project and a scene of a workflow, in lowercase."""

    project: str = Field(default="project", min_length=1)
    projects: str = Field(default="projects", min_length=1)
    scene: str = Field(default="scene", min_length=1)
    scenes: str = Field(default="scenes", min_length=1)

    @property
    def capital_project(self) -> str:
        """The project's name at the start of a sentence: "Film"."""
        return _capitalized(self.project)

    @property
    def capital_scene(self) -> str:
        """The scene's name at the start of a sentence: "Scene"."""
        return _capitalized(self.scene)


def _capitalized(name: str) -> str:
    return name[:1].upper() + name[1:]


_DEFAULT = Names()
_NAMES: ContextVar[Names | None] = ContextVar("names", default=None)


def names() -> Names:
    """What the current project's workflow calls a project and a scene; the defaults outside of one."""
    return _NAMES.get() or _DEFAULT


def with_names(current: Names) -> None:
    """Say current's names from now on in this context (a request's or a job's)."""
    _NAMES.set(current)


def in_words(items: Sequence[str]) -> str:
    """Things as a sentence lists them: "Mara", "Mara and Jo", "Mara, Jo and Sam"."""
    if len(items) <= 2:
        return " and ".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"
