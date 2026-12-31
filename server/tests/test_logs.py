import json
import logging
import sys

from server import logs
from server.config import Settings


def make_record(fields=None, exc_info=None, message="step finished"):
    record = logging.LogRecord("server.test", logging.INFO, __file__, 1, message, None, exc_info)
    if fields is not None:
        record.fields = fields
    return record


def raised_exc_info(message="boom"):
    try:
        raise ValueError(message)
    except ValueError:
        return sys.exc_info()


def settings(**overrides):
    values = dict(mythra_db_host="h", mythra_db_port=1, mythra_db_user="u", mythra_db_password="p",
                  mythra_db_name="n", mythra_test_db_name="t")
    return Settings.load(None, **{**values, **overrides})


# Formatters


def test_text_format_shows_the_message_and_fields():
    line = logs.TextFormatter().format(make_record({"scene": 1, "target": "scene 1 shot_02", "seconds": 0.12345}))
    assert line.endswith('INFO server.test: step finished scene=1 target="scene 1 shot_02" seconds=0.123')


def test_text_format_quotes_values_that_would_be_ambiguous():
    line = logs.TextFormatter().format(make_record({"empty": "", "equals": "a=b", "quote": 'say "hi"'}))
    assert line.endswith('empty="" equals="a=b" quote="say \\"hi\\""')


def test_text_format_appends_tracebacks():
    line = logs.TextFormatter().format(make_record(exc_info=raised_exc_info()))
    assert "Traceback" in line and line.rstrip().endswith("ValueError: boom")


def test_text_format_quotes_values_with_characters_that_arent_printable():
    # An escape, a NUL, a delete, a C1 control, one that turns the text's direction, a line separator: a terminal
    # showing the log would follow some of them.
    fields = {"escape": "/jobs/\x1b[2J", "nul": "a\x00b", "delete": "a\x7fb", "csi": "\x9b2J", "override": "a\u202eb",
              "separator": "a\u2028b"}
    line = logs.TextFormatter().format(make_record(fields))
    assert line.endswith('escape="/jobs/\\u001b[2J" nul="a\\u0000b" delete="a\\u007fb" csi="\\u009b2J" '
                         'override="a\\u202eb" separator="a\\u2028b"')
    assert line.isprintable()


def test_text_format_writes_printable_values_as_they_are():
    # An escape typed out, in six characters, isn't quoted, so it can be told from a real one.
    fields = {"path": "/jobs/12", "take": 2, "title": "לילה", "typed": "/jobs/\\u001b"}
    line = logs.TextFormatter().format(make_record(fields))
    assert line.endswith("path=/jobs/12 take=2 title=לילה typed=/jobs/\\u001b")


def test_text_format_keeps_a_value_with_a_line_break_on_one_line():
    line = logs.TextFormatter().format(make_record({"error": "first\nsecond\r\x0bthird"}))
    assert line.endswith('error="first\\nsecond\\r\\u000bthird"')
    assert len(line.splitlines()) == 1


def test_text_format_writes_a_tracebacks_unprintable_characters_as_escapes():
    line = logs.TextFormatter().format(make_record(exc_info=raised_exc_info("no voice \x1b[2J\x00\u202e\rלילה")))
    # The traceback's own lines are kept, and so are letters that are printable.
    assert "\nTraceback (most recent call last):\n" in line
    assert line.endswith("ValueError: no voice \\u001b[2J\\u0000\\u202e\\rלילה")
    assert all(character.isprintable() or character == "\n" for character in line)


def test_text_format_keeps_a_tracebacks_tabs():
    line = logs.TextFormatter().format(make_record(exc_info=raised_exc_info("first\tsecond\x0bthird")))
    assert line.endswith("ValueError: first\tsecond\\u000bthird")


def test_records_without_fields_still_format():
    assert logs.TextFormatter().format(make_record()).endswith("INFO server.test: step finished")


def test_json_format_is_one_parsable_object():
    data = json.loads(logs.JsonFormatter().format(make_record({"scene": 1}, raised_exc_info())))
    fields = (data["message"], data["level"], data["logger"], data["scene"])
    assert fields == ("step finished", "INFO", "server.test", 1)
    assert "ValueError: boom" in data["error"]
    assert data["time"]


def test_json_fields_cannot_replace_the_standard_keys():
    data = json.loads(logs.JsonFormatter().format(make_record({"message": "spoofed"})))
    assert data["message"] == "step finished"


def test_json_format_escapes_what_isnt_printable():
    line = logs.JsonFormatter().format(make_record({"path": "/jobs/\x1b[2J\u202e"}, raised_exc_info("\x1b")))
    assert line.isprintable()
    assert json.loads(line)["path"] == "/jobs/\x1b[2J\u202e"


# Context


def test_log_context_nests_and_restores(caplog):
    caplog.set_level(logging.INFO, logger=logs.ROOT_LOGGER)
    logger = logging.getLogger("server.test")

    with logs.log_context(project="p", scene=1):
        with logs.log_context(step="voice"):
            logs.log_event(logger, logging.INFO, "inner", take=2)
        logs.log_event(logger, logging.INFO, "outer")
    logs.log_event(logger, logging.INFO, "after")

    assert {record.getMessage(): record.fields for record in caplog.records} == {
        "inner": {"project": "p", "scene": 1, "step": "voice", "take": 2},
        "outer": {"project": "p", "scene": 1},
        "after": {},
    }


def test_records_point_at_the_code_that_logged(caplog):
    caplog.set_level(logging.INFO, logger=logs.ROOT_LOGGER)
    logs.log_event(logging.getLogger("server.test"), logging.INFO, "event")
    assert caplog.records[0].filename == "test_logs.py"


def test_fields_set_to_none_are_left_out(caplog):
    caplog.set_level(logging.INFO, logger=logs.ROOT_LOGGER)
    with logs.log_context(scene=None):
        logs.log_event(logging.getLogger("server.test"), logging.INFO, "event", take=None, step="voice")
    assert caplog.records[0].fields == {"step": "voice"}


# Setup


def test_configure_logging_applies_the_settings_once(capsys):
    logs.configure_logging(settings(mythra_log_level="DEBUG", mythra_log_format="json"))
    logs.configure_logging(settings(mythra_log_level="DEBUG", mythra_log_format="json"))

    server_logger = logging.getLogger(logs.ROOT_LOGGER)
    handlers = [h for h in server_logger.handlers if isinstance(h, logs._ServerHandler)]
    assert len(handlers) == 1
    assert isinstance(handlers[0].formatter, logs.JsonFormatter)
    assert (server_logger.level, server_logger.propagate) == (logging.DEBUG, False)

    logs.log_event(logging.getLogger("server.test"), logging.DEBUG, "hello", scene=1)
    assert json.loads(capsys.readouterr().err)["scene"] == 1


def test_configured_level_filters_lower_levels(capsys):
    logs.configure_logging(settings(mythra_log_level="WARNING"))
    logs.log_event(logging.getLogger("server.test"), logging.INFO, "quiet")
    logs.log_event(logging.getLogger("server.test"), logging.WARNING, "loud")
    err = capsys.readouterr().err
    assert "loud" in err and "quiet" not in err
