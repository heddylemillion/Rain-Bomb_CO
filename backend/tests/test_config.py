from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _no_log_level_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)


def test_log_level_defaults_to_info_when_nothing_sets_it() -> None:
    assert Settings(_env_file=None).log_level == "INFO"


def test_settings_read_the_shared_env_file_and_ignore_other_services_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("POSTGRES_USER=rainburst\nPOSTGRES_PORT=5432\nLOG_LEVEL=DEBUG\n")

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
