import importlib
import shutil
import sys

from server import clients
from server.paths import CLIENTS_DIR


def module_name(path):
    """Dotted module name of a .py file under the clients package."""
    parts = path.relative_to(CLIENTS_DIR).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join([clients.__name__, *parts])


def test_every_client_module_is_imported():
    module_names = {module_name(path) for path in CLIENTS_DIR.rglob("*.py")} - {clients.__name__}
    assert module_names
    for name in module_names:
        assert name in sys.modules, f"{name} was not imported"


def test_new_modules_are_imported_without_explicit_import(tmp_path, monkeypatch):
    # Run the real clients/__init__.py in a throwaway package so the source tree isn't touched.
    package_dir = tmp_path / "fake_clients"
    nested_dir = package_dir / "nested"
    nested_dir.mkdir(parents=True)
    shutil.copy(CLIENTS_DIR / "__init__.py", package_dir / "__init__.py")
    (package_dir / "top.py").write_text("LOADED = True\n")
    (nested_dir / "__init__.py").write_text("")
    (nested_dir / "deep.py").write_text("LOADED = True\n")

    monkeypatch.syspath_prepend(str(tmp_path))
    new_modules = ["fake_clients", "fake_clients.top", "fake_clients.nested", "fake_clients.nested.deep"]
    for name in new_modules:
        monkeypatch.delitem(sys.modules, name, raising=False)

    importlib.import_module("fake_clients")

    assert sys.modules["fake_clients.top"].LOADED
    assert sys.modules["fake_clients.nested.deep"].LOADED
