"""Lint and type errors fail the suite like any other failure. Both tools read their settings from pyproject.toml."""

import subprocess
import sys
from pathlib import Path

from server.paths import SERVER_DIR

# The tools are installed next to this Python by the server's dev extra.
BIN_DIR = Path(sys.executable).parent


def run(tool, *args):
    return subprocess.run([str(BIN_DIR / tool), *args], cwd=SERVER_DIR, capture_output=True, text=True)


def test_ruff_finds_no_problems():
    result = run("ruff", "check", ".")
    assert result.returncode == 0, result.stdout + result.stderr


def test_pyright_finds_no_type_errors():
    result = run("pyright")
    assert result.returncode == 0, result.stdout + result.stderr
