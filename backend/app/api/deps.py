"""Dependencies shared by the API routes (overridable in tests)."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Path, Query
from sqlalchemy.orm import Session

from app.core.db import get_sessionmaker


def get_db() -> Iterator[Session]:
    """A database session for one request."""
    with get_sessionmaker()() as session:
        yield session


def get_now() -> datetime:
    """The current time (UTC)."""
    return datetime.now(UTC)


# area.id is a 4-byte integer column: anything outside it is a 422, not a database error.
_AREA_ID_MAX = 2_147_483_647
AreaIdPath = Annotated[int, Path(ge=1, le=_AREA_ID_MAX, description="Tambon code")]
AreaIdQuery = Annotated[
    int | None, Query(ge=1, le=_AREA_ID_MAX, description="Only this area (tambon code)")
]
