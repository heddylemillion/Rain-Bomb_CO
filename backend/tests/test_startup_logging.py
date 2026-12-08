import logging

import pytest
from fastapi.testclient import TestClient

from app.core.logging import configure_logging
from app.main import app


def test_api_startup_sets_the_root_log_level_from_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    with TestClient(app):
        assert logging.getLogger().level == logging.DEBUG


def test_log_capture_still_works_after_api_startup(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "INFO")

    with TestClient(app):
        logging.getLogger("app.probe").info("recorded after startup")

    assert "recorded after startup" in caplog.text


def test_configuring_logging_twice_writes_each_record_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    logging.getLogger("app.probe").info("only once")

    assert capsys.readouterr().err.count("only once") == 1
