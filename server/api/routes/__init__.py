"""The API's routes, one router per module. The app includes every module's router, behind a login unless the module
sets PUBLIC = True, so a new module needs nothing else."""

import importlib
import pkgutil
from types import ModuleType


def route_modules() -> list[ModuleType]:
    """Every module of this package, by name, each with its router."""
    modules = [importlib.import_module(info.name) for info in pkgutil.iter_modules(__path__, f"{__name__}.")]
    for module in modules:
        if not hasattr(module, "router"):
            raise TypeError(f"{module.__name__} has no router; every module in {__name__} is one router's routes")
    return sorted(modules, key=lambda module: module.__name__)
