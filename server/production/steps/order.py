"""Finds every step in this package and puts them in order.

Each step class says where it goes with AFTER and BEFORE, so adding a step takes only its own module:

    class GradingStep(Step):
        NAME = "grading"
        AFTER = "video"
        BEFORE = "lipsync"
"""

import importlib
import inspect
import pkgutil

from server.production import steps
from server.production.steps.base_step import Step


class StepOrderError(TypeError):
    """Steps don't set AFTER and BEFORE, name steps that don't exist, or don't give exactly one order."""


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


def order_steps(classes: list[type[Step]]) -> list[type[Step]]:
    """The step classes in the one order their AFTER and BEFORE allow."""
    by_name: dict[str, type[Step]] = {}
    for cls in classes:
        missing = [attribute for attribute in ("NAME", "AFTER", "BEFORE") if not hasattr(cls, attribute)]
        if missing:
            raise StepOrderError(f"{cls.__name__} must set {' and '.join(missing)} (None for no step on that side)")
        if cls.NAME in by_name:
            raise StepOrderError(f"{by_name[cls.NAME].__name__} and {cls.__name__} are both named {cls.NAME!r}")
        by_name[cls.NAME] = cls

    # The names of the steps that must come before each step.
    earlier: dict[str, set[str]] = {name: set() for name in by_name}
    for cls in classes:
        for neighbour in (cls.AFTER, cls.BEFORE):
            if neighbour is not None and neighbour not in by_name:
                raise StepOrderError(f"{cls.__name__} is ordered next to {neighbour!r}, which isn't a step")
        if cls.AFTER is not None:
            earlier[cls.NAME].add(cls.AFTER)
        if cls.BEFORE is not None:
            earlier[cls.BEFORE].add(cls.NAME)

    ordered: list[str] = []
    while len(ordered) < len(by_name):
        placed = set(ordered)
        ready = sorted(name for name in by_name if name not in placed and earlier[name] <= placed)
        if not ready:
            left = sorted(set(by_name) - placed)
            raise StepOrderError(f"Steps {', '.join(left)} can't be ordered: their AFTER and BEFORE form a cycle")
        if len(ready) > 1:
            place = f"after {ordered[-1]!r}" if ordered else "first"
            raise StepOrderError(
                f"Steps {', '.join(ready)} could each come {place}; set AFTER or BEFORE so only one of them can"
            )
        ordered.append(ready[0])
    return [by_name[name] for name in ordered]
