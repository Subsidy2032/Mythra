"""The tracked files' text (server/config_files.py): whichever file it is, one that can't be read as TOML is refused
with its loader's own error, naming the file once and what's wrong with it."""

import pytest

from server.config_files import read_toml
from server.costs.prices import PricesConfigError, load_prices
from server.deployment.demo import DemoConfigError, load_demo
from server.deployment.settings import DeploymentSettings
from server.production.limits import LimitsConfigError, load_limits
from server.production.workflow import WorkflowError, load_workflows

# Whatever reads a tracked file, given the file, with the error it raises: each file's loader, a workflow's with its
# directory, and the settings, which read the prices and the limits when the API and the workers start.
READERS = [
    pytest.param(lambda path, sessions: load_demo(path), DemoConfigError, id="demo"),
    pytest.param(lambda path, sessions: load_limits(path), LimitsConfigError, id="limits"),
    pytest.param(lambda path, sessions: load_prices(path), PricesConfigError, id="prices"),
    pytest.param(lambda path, sessions: load_workflows(path.parent), WorkflowError, id="workflows"),
    pytest.param(lambda path, sessions: DeploymentSettings(sessions, limits_file=path), LimitsConfigError,
                 id="settings-limits"),
    pytest.param(lambda path, sessions: DeploymentSettings(sessions, prices_file=path), PricesConfigError,
                 id="settings-prices"),
]
# A file's bytes that can't be read, and what's said of them after the file's name. What isn't TOML is told in
# tomllib's words, which have no colon, so the name can't be there twice.
UNREADABLE = [
    pytest.param(b"hours = 24 hours\n", r"[^:]+ \(at line 1, column 12\)", id="not-toml"),
    pytest.param(b"hours = 24\nhours = 48\n", r"[^:]+ \(at line 2, column 11\)", id="key-twice"),
    pytest.param(b'hours = 24\nname = "caf\xe9"\n', r"The text isn't UTF-8 \(at line 2\)", id="not-utf-8"),
    pytest.param(b"hours = " + b"1" * 4301 + b"\n",
                 "A whole number has more than 4,300 digits, the most that's read", id="4301-digits"),
    pytest.param(b"hours = " + b"[" * 100_000 + b"]" * 100_000 + b"\n",
                 "Arrays, tables or a key's parts are nested too deep to read", id="nested-too-deep"),
]


@pytest.mark.parametrize("read, error", READERS)
@pytest.mark.parametrize("written, said", UNREADABLE)
def test_a_file_that_cant_be_read_is_refused_naming_it_once(tmp_path, db_sessions, read, error, written, said):
    path = tmp_path / "tuned.toml"
    path.write_bytes(written)
    with pytest.raises(error, match=rf"^tuned\.toml: {said}$"):
        read(path, db_sessions)


def test_a_file_an_editor_started_with_a_byte_order_mark_is_read_as_any_other(tmp_path):
    path = tmp_path / "tuned.toml"
    path.write_bytes(b'\xef\xbb\xbfhours = 24\nname = "caf\xc3\xa9"\n')
    assert read_toml(path, DemoConfigError) == {"hours": 24, "name": "café"}
