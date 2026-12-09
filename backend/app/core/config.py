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
    # Comma-separated adapter names, in order of preference (see services/ingestion/registry.py).
    ingest_adapters: str = "mock"
    # Scenario of the mock adapter: normal or rain_bomb. The worker's --scenario overrides it.
    mock_scenario: Literal["normal", "rain_bomb"] = "normal"

    @field_validator("log_level", mode="before")
    @classmethod
    def _accept_any_letter_case(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @property
    def ingest_adapter_names(self) -> tuple[str, ...]:
        """INGEST_ADAPTERS split into names, blanks dropped."""
        return tuple(name.strip() for name in self.ingest_adapters.split(",") if name.strip())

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
