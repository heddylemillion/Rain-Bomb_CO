import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# The single .env at the repo root, located from this file (backend/app/core/config.py,
# three levels up) rather than from the working directory. Inside the containers only
# backend/ is mounted, so this path does not exist there and every value comes from the
# environment that docker compose injects.
_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Runtime configuration: environment variables first, then the root .env file."""

    # extra="ignore": the shared .env also carries keys that belong to other services.
    # env_ignore_empty: a key left blank (LOG_LEVEL=) means "use the default".
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # "json" for structured single-line logs, or "text" for plain human-readable lines.
    log_format: Literal["json", "text"] = "json"
    # Optional HTTPS webhook that receives sanitized unhandled-exception JSON events.
    error_tracking_webhook_url: str = ""

    # Per-client shared Redis rate limits for public write endpoints (0 disables).
    chat_rate_limit_requests: int = Field(default=20, ge=0)
    chat_rate_limit_window_seconds: int = Field(default=60, gt=0)
    report_rate_limit_requests: int = Field(default=10, ge=0)
    report_rate_limit_window_seconds: int = Field(default=60, gt=0)
    rate_limit_redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    trusted_proxy_ips: str = ""

    # The same POSTGRES_* variables that create the database in the db service.
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str
    # Defaults suit a process on the host talking to the published port. docker compose
    # overrides both for the containers, which reach the database at db:5432.
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # Worker: fetch from every adapter and score every area this often.
    ingest_interval_minutes: int = Field(default=15, gt=0)
    # A source whose newest reading (or forecast issue) is older than this is stale: its
    # input is left out of the score (and shown as "ข้อมูลล่าช้า" in the UI). Hourly data is
    # stamped at the end of its hour, so this must exceed 60 minutes plus the ingest interval
    # plus the source's publication delay.
    stale_threshold_minutes: int = Field(default=90, gt=0)
    scheduler_stale_minutes: int = Field(default=30, gt=0)
    rain_data_stale_minutes: int = Field(default=90, gt=0)
    # Comma-separated adapter names, in order of preference (see services/ingestion/registry.py).
    ingest_adapters: str = "mock"
    # Scenario of the mock adapter: normal or rain_bomb. The worker's --scenario overrides it.
    mock_scenario: Literal["normal", "rain_bomb"] = "normal"

    # Chatbot: OpenRouter's Anthropic-compatible API; credentials are never logged.
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api"
    embedding_provider: Literal["sentence-transformers"] = "sentence-transformers"
    embedding_model: str = "intfloat/multilingual-e5-small"
    emergency_numbers: str = "191,1669,1784"

    # Web Push (VAPID). Generate a pair with `python -m app.scripts.generate_vapid`. Without
    # both keys alerts are still raised and stored, but nothing is pushed.
    vapid_public_key: str = ""
    vapid_private_key: SecretStr = SecretStr("")
    # Contact the push services may use about this sender: mailto: or https:. The default is
    # a placeholder that must be replaced before testing on real phones.
    vapid_subject: str = "mailto:alerts@example.invalid"

    # Alert policy (CLAUDE.md section 7, services/alerts/policy.py).
    # Urgent (high) alerts wait for a person to approve them.
    urgent_requires_approval: bool = True
    # No new alert of the same tier for the same area within this many minutes.
    alert_cooldown_minutes: int = Field(default=60, ge=0)
    # A tier only drops once the score is this many points below the tier's threshold.
    alert_hysteresis_points: int = Field(default=5, ge=0)
    # An urgent alert nobody acknowledged on a device is pushed there again after this many
    # minutes, at most MAX_RESENDS times (failed attempts included).
    ack_resend_minutes: int = Field(default=10, gt=0)
    max_resends: int = Field(default=3, ge=0)
    # How long a push service keeps a notification for a phone that is offline (seconds).
    # ASSUMPTION: one hour; an alert in force is shown again when the app is next opened.
    # 2419200 (28 days) is the longest that push services accept.
    push_ttl_seconds: int = Field(default=3600, ge=0, le=2_419_200)
    # Hosts a push subscription's endpoint may point at, comma-separated; "*.example.com"
    # means any subdomain of example.com. Subscriptions to any other host are refused, so
    # the dispatcher can only ever POST to a push service.
    push_endpoint_hosts: str = (
        "fcm.googleapis.com,updates.push.services.mozilla.com,web.push.apple.com,"
        "*.notify.windows.com"
    )

    # Admin dashboard (Phase 8). JWT_SECRET is required only when an admin endpoint is used.
    jwt_secret: SecretStr = SecretStr("")
    jwt_expiry_minutes: int = Field(default=480, gt=0)
    report_upload_dir: str = "data/uploads"
    admin_email: str = ""
    admin_password: SecretStr = SecretStr("")

    @field_validator("log_level", mode="before")
    @classmethod
    def _accept_any_letter_case(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("trusted_proxy_ips")
    @classmethod
    def _validate_trusted_proxy_ips(cls, value: str) -> str:
        proxies = [proxy.strip() for proxy in value.split(",") if proxy.strip()]
        for proxy in proxies:
            try:
                network = ipaddress.ip_network(proxy, strict=False)
            except ValueError as error:
                raise ValueError("TRUSTED_PROXY_IPS must contain IP addresses or CIDRs") from error
            if network.prefixlen == 0:
                raise ValueError("TRUSTED_PROXY_IPS must not trust every IP")
        return ",".join(proxies)

    @field_validator("emergency_numbers")
    @classmethod
    def _require_emergency_numbers(cls, value: str) -> str:
        numbers = tuple(number.strip() for number in value.split(",") if number.strip())
        if not numbers or any(not number.isdecimal() for number in numbers):
            raise ValueError("EMERGENCY_NUMBERS must contain comma-separated digits")
        return value

    @property
    def ingest_adapter_names(self) -> tuple[str, ...]:
        """INGEST_ADAPTERS split into names, blanks dropped."""
        return tuple(name.strip() for name in self.ingest_adapters.split(",") if name.strip())

    @property
    def push_endpoint_host_patterns(self) -> tuple[str, ...]:
        """PUSH_ENDPOINT_HOSTS split into lower-case host patterns, blanks dropped."""
        return tuple(
            host.strip().lower() for host in self.push_endpoint_hosts.split(",") if host.strip()
        )

    @property
    def emergency_number_list(self) -> tuple[str, ...]:
        """EMERGENCY_NUMBERS split into numbers, with blanks dropped."""
        return tuple(
            number.strip() for number in self.emergency_numbers.split(",") if number.strip()
        )

    @property
    def database_url(self) -> URL:
        """SQLAlchemy URL for the project database (psycopg 3 driver)."""
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once."""
    return Settings()
