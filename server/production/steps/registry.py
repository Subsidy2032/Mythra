"""Finds every step in this package. Which of them a project runs, and in what order, is its workflow's
(server/production/workflow.py), so adding a step takes its own module and a line in the workflow files that use it.
"""

import importlib
import inspect
import pkgutil
from functools import cache

from server.production import steps
from server.production.steps.base_step import LineMaker, Step


def step_classes() -> list[type[Step]]:
    """Every concrete step class defined in a module of this package."""
    classes = []
    for module_info in pkgutil.iter_modules(steps.__path__, f"{steps.__name__}."):
        module = importlib.import_module(module_info.name)
        classes.extend(
            cls
            for _, cls in inspect.getmembers(module, inspect.isclass)
            if issubclass(cls, Step) and cls.__module__ == module.__name__ and not inspect.isabstract(cls)
        )
    return classes


@cache
def all_steps() -> dict[str, Step]:
    """One of every step, by name. Raises TypeError for two steps with one name, or a step that makes lines without
    being a LineMaker."""
    found: dict[str, Step] = {}
    for cls in step_classes():
        if cls.NAME in found:
            raise TypeError(f"{type(found[cls.NAME]).__name__} and {cls.__name__} are both named {cls.NAME!r}")
        if "line" in cls.MAKES and not issubclass(cls, LineMaker):
            raise TypeError(f"{cls.__name__} makes lines, so it must be a LineMaker")
        found[cls.NAME] = cls()
    return found
