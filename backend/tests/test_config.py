from pathlib import Path

import pytest
import yaml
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


@pytest.mark.parametrize("value", ["*", "0.0.0.0/0", "::/0", "not-an-ip"])
def test_unbounded_or_invalid_trusted_proxy_ips_are_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_trusted_proxy_ips_accepts_specific_addresses_and_networks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", " 192.0.2.10 , 2001:db8::/32 ")

    assert Settings(_env_file=None).trusted_proxy_ips == "192.0.2.10,2001:db8::/32"


def test_compose_keeps_redis_private_and_starts_backend_when_it_is_unhealthy() -> None:
    compose_path = REPO_ROOT / "docker-compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    redis_service = compose["services"]["redis"]
    backend_service = compose["services"]["backend"]

    assert "ports" not in redis_service
    assert "healthcheck" in redis_service
    assert backend_service["depends_on"]["redis"]["condition"] == "service_started"
    assert "--proxy-headers" in " ".join(backend_service["command"])
    assert "--forwarded-allow-ips" in " ".join(backend_service["command"])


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


_ALERT_KEYS = (
    "VAPID_PUBLIC_KEY",
    "VAPID_PRIVATE_KEY",
    "VAPID_SUBJECT",
    "URGENT_REQUIRES_APPROVAL",
    "ALERT_COOLDOWN_MINUTES",
    "ALERT_HYSTERESIS_POINTS",
    "ACK_RESEND_MINUTES",
    "MAX_RESENDS",
    "PUSH_TTL_SECONDS",
    "PUSH_ENDPOINT_HOSTS",
)


def test_alert_and_push_settings_have_the_documented_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in _ALERT_KEYS:
        monkeypatch.delenv(key, raising=False)
    settings = Settings(_env_file=None)
    # Push is off until keys are generated; the subject is a placeholder to replace.
    assert settings.vapid_public_key == ""
    assert settings.vapid_private_key.get_secret_value() == ""
    assert settings.vapid_subject == "mailto:alerts@example.invalid"
    # CLAUDE.md section 7 and the lead's decisions for Phase 6.
    assert settings.urgent_requires_approval is True
    assert settings.alert_cooldown_minutes == 60
    assert settings.alert_hysteresis_points == 5
    assert settings.ack_resend_minutes == 10
    assert settings.max_resends == 3
    assert settings.push_ttl_seconds == 3600
    assert settings.push_endpoint_host_patterns == (
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "web.push.apple.com",
        "*.notify.windows.com",
    )


def test_push_endpoint_hosts_is_a_comma_separated_lower_case_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PUSH_ENDPOINT_HOSTS", " FCM.googleapis.com , *.Notify.Windows.com,,")
    assert Settings(_env_file=None).push_endpoint_host_patterns == (
        "fcm.googleapis.com",
        "*.notify.windows.com",
    )


def test_chat_settings_use_local_embeddings_and_configured_emergency_numbers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in (
        "OPENROUTER_API_KEY",
        "OPENROUTER_MODEL",
        "OPENROUTER_BASE_URL",
        "EMBEDDING_PROVIDER",
        "EMBEDDING_MODEL",
        "EMERGENCY_NUMBERS",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=None)

    assert settings.openrouter_api_key.get_secret_value() == ""
    assert settings.openrouter_model == ""
    assert settings.openrouter_base_url == "https://openrouter.ai/api"
    assert settings.embedding_provider == "sentence-transformers"
    assert settings.embedding_model == "intfloat/multilingual-e5-small"
    assert settings.emergency_number_list == ("191", "1669", "1784")


def test_invalid_emergency_numbers_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMERGENCY_NUMBERS", " , ")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_openrouter_api_key_is_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-secret-value")

    assert "openrouter-secret-value" not in repr(Settings(_env_file=None))


def test_the_vapid_private_key_is_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "vapid-secret-value")
    assert "vapid-secret-value" not in repr(Settings(_env_file=None))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ALERT_COOLDOWN_MINUTES", "-1"),
        ("ALERT_HYSTERESIS_POINTS", "-1"),
        ("ACK_RESEND_MINUTES", "0"),
        ("MAX_RESENDS", "-1"),
        ("PUSH_TTL_SECONDS", "-1"),
        ("PUSH_TTL_SECONDS", "2419201"),
        ("URGENT_REQUIRES_APPROVAL", "maybe"),
    ],
)
def test_invalid_alert_settings_are_refused(
    monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_every_setting_is_listed_in_env_example() -> None:
    # CLAUDE.md iron rule 6: .env.example is updated with every new variable.
    env_example = REPO_ROOT / ".env.example"
    if not env_example.is_file():
        pytest.skip(".env.example is not available here (only backend/ is mounted in containers)")
    text = env_example.read_text(encoding="utf-8")
    listed = {line.split("=", 1)[0] for line in text.splitlines() if "=" in line and line[0] != "#"}
    assert {name.upper() for name in Settings.model_fields} <= listed
