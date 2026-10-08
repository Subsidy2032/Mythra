import subprocess
import sys

# Imports every module of the server package in a fresh interpreter.
IMPORT_ALL_MODULES = """
import importlib
import pkgutil

import server

for module in pkgutil.walk_packages(server.__path__, "server."):
    if not module.name.startswith("server.tests"):
        importlib.import_module(module.name)
"""


def test_server_package_imports_from_any_directory(tmp_path):
    # Run from an unrelated directory so nothing is importable just because of the working directory.
    result = subprocess.run(
        [sys.executable, "-c", IMPORT_ALL_MODULES],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
