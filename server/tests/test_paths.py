from pathlib import Path

import pytest

from server import paths

DEFINED_PATHS = {name: value for name, value in vars(paths).items() if isinstance(value, Path)}
KIND_SUFFIXES = ("_DIR", "_FILE")


def test_server_dir_is_directory_containing_paths_module():
    assert paths.SERVER_DIR == Path(paths.__file__).resolve().parent


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_path_name_states_its_kind(name):
    assert name.endswith(KIND_SUFFIXES), f"{name} must end with one of {KIND_SUFFIXES}"


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_path_is_absolute_and_exists(name):
    path = DEFINED_PATHS[name]
    assert path.is_absolute()
    assert path.exists(), f"{name} points to missing {path}"


@pytest.mark.parametrize("name", DEFINED_PATHS)
def test_path_matches_its_kind(name):
    path = DEFINED_PATHS[name]
    if name.endswith("_DIR"):
        assert path.is_dir(), f"{name} is not a directory"
    elif name.endswith("_FILE"):
        assert path.is_file(), f"{name} is not a file"
