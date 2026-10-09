"""Imports every module in this package, including subpackages, so all clients register themselves."""

import importlib
import pkgutil

for _module in pkgutil.walk_packages(__path__, f"{__name__}."):
    importlib.import_module(_module.name)
