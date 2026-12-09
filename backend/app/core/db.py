from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """The process-wide engine, created on first use.

    pool_pre_ping replaces connections that died while idle, for example after the
    database container was restarted. Every session runs in UTC, so timestamps come back in
    UTC whatever the server's default time zone (no daylight-saving ambiguity).
    """
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        connect_args={"options": "-c TimeZone=UTC"},
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    """Factory for sessions bound to the process-wide engine."""
    return sessionmaker(bind=get_engine())
