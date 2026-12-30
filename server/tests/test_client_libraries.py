"""Each client's LIBRARIES is kept in step with what its modules import.

A client whose libraries are an optional extra of the server lists them by hand (see base_client.py). This reads the
source of the client's module, and of the modules of its package that it imports, directly or through one another,
and fails when one imports a library that the server doesn't always have and LIBRARIES doesn't list, or when LIBRARIES
lists one that none of them imports. The imports are read from the source, and the libraries themselves are never
imported (the modules import them inside their functions), so they needn't be installed, and the result is the same
with the extra or without it.

It goes by whole modules: what a shared module imports counts for every client that uses it, whichever of its
functions the client calls, and so does the package's own __init__.py. An import counts wherever it's written, one
that only a type checker follows or that's tried and may fail included. What isn't read: a module outside the
client's package, or in a folder inside it; an import by a name that's worked out as the code runs, or through
import_module under another name; and what a script run in a process of its own imports (the sound model's
conversion, in stable_audio_sound.py).
"""

import ast
import importlib.metadata
import importlib.util
import inspect
import re
import sys
import tomllib
from functools import cache
from pathlib import Path

import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client.local_client import LocalClient
from server.clients.local_client.local_image_client import LocalImageClient
from server.clients.local_client.local_text_client import LocalTextClient
from server.paths import SERVER_DIR

# The server's own clients that list libraries, and every local client, so one that lists none is checked to import
# none. The registry also has the tests' own clients (conftest's kit), which aren't the server's.
CLIENTS = sorted(
    (
        client
        for client in BaseClient._registry.values()
        if client.__module__.startswith("server.clients.") and (client.LIBRARIES or issubclass(client, LocalClient))
    ),
    key=lambda client: client.__name__,
)

# The functions that import a module by its name.
IMPORTERS = ("import_module", "__import__")


def imported_names(source: bytes, package: str) -> set[str]:
    """The dotted names that a module of the package imports, wherever in it: at its top, inside a function, or by a
    name written out for importlib.import_module or __import__. `from a import b` gives a and a.b, since b may be a
    module."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Call):
            function = node.func
            # The name is the first argument, or name= by its keyword.
            name = node.args[0] if node.args else next((key.value for key in node.keywords if key.arg == "name"), None)
            # importlib.import_module(...), or import_module(...) where the function itself was imported.
            called = function.attr if isinstance(function, ast.Attribute) else getattr(function, "id", None)
            if called in IMPORTERS and isinstance(name, ast.Constant) and isinstance(name.value, str):
                names.add(importlib.util.resolve_name(name.value, package))
    return names


def libraries_imported(module_file: Path, package: str) -> dict[str, set[str]]:
    """The libraries each of a client's modules imports, by file name: the top-level modules that aren't Python's own
    or the server's. The modules are the client's, at module_file, those of its package beside it that it imports,
    directly or through one another, and the package's own __init__.py, which runs before any of them."""
    own = {"server", package.partition(".")[0]}
    libraries: dict[str, set[str]] = {}
    unread = [file for file in (module_file, module_file.with_name("__init__.py")) if file.is_file()]
    while unread:
        file = unread.pop()
        # Modules may import each other (ltx_video.py imports its client back), so each is read once.
        if file.name in libraries:
            continue
        libraries[file.name] = set()
        for name in imported_names(file.read_bytes(), package):
            top_level = name.partition(".")[0]
            # A module of the package, or a name in one (local_client.LocalClient): the file its first part names.
            beside = module_file.with_name(name.removeprefix(f"{package}.").partition(".")[0] + ".py")
            if name.startswith(f"{package}.") and beside.is_file():
                unread.append(beside)
            elif top_level not in own | sys.stdlib_module_names:
                libraries[file.name].add(top_level)
    return libraries


def normalised(distribution: str) -> str:
    """A distribution's name as pip compares them: Pillow and pillow, typing_extensions and typing-extensions."""
    return re.sub(r"[-_.]+", "-", distribution).lower()


@cache
def main_dependencies() -> frozenset[str]:
    """The distributions every server has: pyproject.toml's dependencies, without their versions and extras."""
    with (SERVER_DIR / "pyproject.toml").open("rb") as file:
        requirements = tomllib.load(file)["project"]["dependencies"]
    # A requirement starts with its distribution's name: "psycopg[binary]==3.3.6".
    names = (re.split(r"[^A-Za-z0-9._-]", requirement, maxsplit=1)[0] for requirement in requirements)
    return frozenset(normalised(name) for name in names)


# Which distributions each top-level module comes with, of those installed here; looked up once.
distributions = cache(importlib.metadata.packages_distributions)


def always_installed(library: str) -> bool:
    """Whether a top-level module comes with one of the server's main dependencies (numpy), which no extra decides.
    Those are installed wherever the tests run, so the answer doesn't depend on what else is."""
    return any(normalised(name) in main_dependencies() for name in distributions().get(library, ()))


def out_of_step(listed: tuple[str, ...], imported: dict[str, set[str]]) -> tuple[dict[str, list[str]], list[str]]:
    """How a client's LIBRARIES differs from what its modules import: the libraries imported but not listed, each with
    the files that import it, and those listed that no module imports. One the server always has needn't be listed."""
    files: dict[str, list[str]] = {}
    for file, libraries in sorted(imported.items()):
        for library in sorted(libraries):
            files.setdefault(library, []).append(file)
    unlisted = {
        library: importing
        for library, importing in sorted(files.items())
        if library not in listed and not always_installed(library)
    }
    return unlisted, sorted(set(listed) - set(files))


def test_the_local_clients_are_checked():
    # Both kinds: one that lists libraries, and one that lists none and so must import none.
    assert LocalImageClient in CLIENTS
    assert LocalTextClient in CLIENTS


@pytest.mark.parametrize("client", CLIENTS, ids=lambda client: client.__name__)
def test_a_client_lists_the_libraries_its_modules_import(client):
    imported = libraries_imported(Path(inspect.getfile(client)), client.__module__.rpartition(".")[0])
    unlisted, unused = out_of_step(client.LIBRARIES, imported)
    assert not unlisted, (
        f"{client.__name__}'s code imports {unlisted}, which its LIBRARIES doesn't list: a server without it would "
        "list the client's models as able to run, and they'd fail when a step runs. Add it to LIBRARIES (or to "
        "pyproject.toml's dependencies, if every server is to have it)."
    )
    assert not unused, (
        f"{client.__name__}.LIBRARIES lists {unused}, which none of the modules it uses "
        f"({', '.join(sorted(imported))}) imports: a server without it would list the client's models as not "
        "installed for nothing. Take it out."
    )


CLIENT_MODULE = """
from fake_local import runner
from server.clients.base_client import BaseClient
"""
RUNNER_MODULE = """
import importlib
import json

import numpy

from server.clients.video_files import mp4_from_frames

from .helper import save


def load():
    import torch
    from diffusers.pipelines import ltx2

    return importlib.import_module("kokoro.model")
"""
HELPER_MODULE = """
from importlib import import_module


def save():
    import soundfile

    import_module("soxr")
    import_module(name="transformers.models")
    return __import__("huggingface_hub.utils")


if __name__ == "__main__":
    from fake_local.fake_client import FakeClient
"""


def test_imports_are_read_from_a_clients_modules_and_compared_both_ways(tmp_path):
    # A throwaway package that's only read: its __init__.py, a client, the runner it imports, a helper the runner
    # imports (which imports the client back), and a module that none of them imports.
    package_dir = tmp_path / "fake_local"
    package_dir.mkdir()
    (package_dir / "__init__.py").write_text("import accelerate\n")
    (package_dir / "fake_client.py").write_text(CLIENT_MODULE)
    (package_dir / "runner.py").write_text(RUNNER_MODULE)
    (package_dir / "helper.py").write_text(HELPER_MODULE)
    (package_dir / "unused.py").write_text("import scipy\n")

    imported = libraries_imported(package_dir / "fake_client.py", "fake_local")

    assert imported == {
        "__init__.py": {"accelerate"},
        "fake_client.py": set(),
        "runner.py": {"numpy", "torch", "diffusers", "kokoro"},
        # By a plain import, by import_module with the name first and by its keyword, and by __import__.
        "helper.py": {"soundfile", "soxr", "transformers", "huggingface_hub"},
    }
    # kokoro is imported but not listed, and torchao is listed but not imported. numpy is the server's own, so it
    # may be listed or not.
    rest = ("accelerate", "torch", "diffusers", "soundfile", "soxr", "transformers", "huggingface_hub")
    assert out_of_step((*rest, "torchao"), imported) == ({"kokoro": ["runner.py"]}, ["torchao"])
    assert out_of_step((*rest, "kokoro", "numpy"), imported) == ({}, [])
    assert out_of_step((), {"runner.py": {"soundfile"}, "helper.py": {"soundfile"}}) == (
        {"soundfile": ["helper.py", "runner.py"]}, [],
    )
