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


def raised_exc_info():
    try:
        raise ValueError("boom")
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
