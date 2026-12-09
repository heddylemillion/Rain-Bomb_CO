"""Dependencies shared by the API routes (overridable in tests)."""

from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker


def get_db() -> Iterator[Session]:
    """A database session for one request."""
    with get_sessionmaker()() as session:
        yield session


def get_now() -> datetime:
    """The current time (UTC)."""
    return datetime.now(UTC)
