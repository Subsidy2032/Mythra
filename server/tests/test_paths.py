from pathlib import Path

import pytest

from server import paths

DEFINED_PATHS = {name: value for name, value in vars(paths).items() if isinstance(value, Path)}
REQUIRED_PATHS = {name: path for name, path in DEFINED_PATHS.items() if name not in paths.OPTIONAL_PATHS}
KIND_SUFFIXES = ("_DIR", "_FILE")


def test_server_dir_is_directory_containing_paths_module():
    assert paths.SERVER_DIR == Path(paths.__file__).resolve().parent


def test_optional_paths_are_defined_paths():
    assert paths.OPTIONAL_PATHS <= set(DEFINED_PATHS)


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_path_name_states_its_kind(name):
    assert name.endswith(KIND_SUFFIXES), f"{name} must end with one of {KIND_SUFFIXES}"


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_path_is_absolute(name):
    assert DEFINED_PATHS[name].is_absolute()


@pytest.mark.parametrize("name", REQUIRED_PATHS)
def test_required_path_exists(name):
    path = REQUIRED_PATHS[name]
    assert path.exists(), f"{name} points to missing {path}"


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_existing_path_matches_its_kind(name):
    path = DEFINED_PATHS[name]
    if not path.exists():
        return
    if name.endswith("_DIR"):
        assert path.is_dir(), f"{name} is not a directory"
    elif name.endswith("_FILE"):
        assert path.is_file(), f"{name} is not a file"
