from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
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

    @field_validator("log_level", mode="before")
    @classmethod
    def _accept_any_letter_case(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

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
