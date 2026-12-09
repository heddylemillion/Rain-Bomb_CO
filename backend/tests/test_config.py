from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import make_url

from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_log_level_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)


def test_log_level_defaults_to_info_when_nothing_sets_it() -> None:
    assert Settings(_env_file=None).log_level == "INFO"


def test_settings_read_the_shared_env_file_and_ignore_other_services_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("FRONTEND_PORT=3000\nBACKEND_PORT=8000\nLOG_LEVEL=DEBUG\n")

    assert Settings(_env_file=env_file).log_level == "DEBUG"


def test_log_level_is_accepted_in_any_letter_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "info")

    assert Settings(_env_file=None).log_level == "INFO"


def test_blank_log_level_falls_back_to_the_default(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=\n")

    assert Settings(_env_file=env_file).log_level == "INFO"


def test_unknown_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_load_the_env_file_at_the_repo_root() -> None:
    assert Path(Settings.model_config["env_file"]) == REPO_ROOT / ".env"


def test_database_url_is_built_from_the_postgres_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_USER", "u")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p")
    monkeypatch.setenv("POSTGRES_DB", "d")
    monkeypatch.setenv("POSTGRES_HOST", "h")
    monkeypatch.setenv("POSTGRES_PORT", "6000")

    url = Settings(_env_file=None).database_url

    assert url.render_as_string(hide_password=False) == "postgresql+psycopg://u:p@h:6000/d"


def test_database_host_defaults_to_localhost_for_runs_on_the_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    monkeypatch.delenv("POSTGRES_PORT", raising=False)

    url = Settings(_env_file=None).database_url

    assert (url.host, url.port) == ("localhost", 5432)


def test_password_with_special_characters_survives_in_the_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/w:rd")

    url = Settings(_env_file=None).database_url

    assert make_url(url.render_as_string(hide_password=False)).password == "p@ss/w:rd"


def test_the_database_password_is_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "top-secret-value")

    settings = Settings(_env_file=None)

    assert "top-secret-value" not in repr(settings)
    assert "top-secret-value" not in str(settings.database_url)


def test_settings_without_a_database_password_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_ingestion_settings_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "INGEST_INTERVAL_MINUTES",
        "STALE_THRESHOLD_MINUTES",
        "INGEST_ADAPTERS",
        "MOCK_SCENARIO",
    ):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=None)
    assert settings.ingest_interval_minutes == 15
    assert settings.stale_threshold_minutes == 90
    assert settings.ingest_adapter_names == ("mock",)
    assert settings.mock_scenario == "normal"


def test_ingest_adapters_is_a_comma_separated_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGEST_ADAPTERS", " mock , tmd,,")
    assert Settings(_env_file=None).ingest_adapter_names == ("mock", "tmd")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("INGEST_INTERVAL_MINUTES", "0"),
        ("STALE_THRESHOLD_MINUTES", "-5"),
        ("MOCK_SCENARIO", "flood"),
    ],
)
def test_invalid_ingestion_settings_are_refused(
    monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
