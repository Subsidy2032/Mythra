import importlib
import shutil
import sys

from server import clients
from server.paths import CLIENTS_DIR


def test_every_client_module_is_imported():
    module_names = {path.stem for path in CLIENTS_DIR.glob("*.py") if path.stem != "__init__"}
    assert module_names
    for name in module_names:
        assert f"{clients.__name__}.{name}" in sys.modules


def test_new_module_is_imported_without_explicit_import(tmp_path, monkeypatch):
    # Run the real clients/__init__.py in a throwaway package so the source tree isn't touched.
    package_dir = tmp_path / "fake_clients"
    package_dir.mkdir()
    shutil.copy(CLIENTS_DIR / "__init__.py", package_dir / "__init__.py")
    (package_dir / "first.py").write_text("LOADED = True\n")
    (package_dir / "second.py").write_text("LOADED = True\n")

    monkeypatch.syspath_prepend(str(tmp_path))
    for name in ["fake_clients", "fake_clients.first", "fake_clients.second"]:
        monkeypatch.delitem(sys.modules, name, raising=False)

    importlib.import_module("fake_clients")

    assert sys.modules["fake_clients.first"].LOADED
    assert sys.modules["fake_clients.second"].LOADED
