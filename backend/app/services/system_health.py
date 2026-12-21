"""Persist safe, latest-only health outcomes shared by API and worker processes."""

from datetime import datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ComponentHealth
from app.models.component_health import HealthComponent, HealthDetail, HealthState


def record_component_health(
    session: Session,
    component: HealthComponent,
    status: HealthState,
    detail: HealthDetail,
    checked_at: datetime,
) -> None:
    """Upsert a fixed health signal without storing exception messages or request data."""
    statement = insert(ComponentHealth).values(
        component=component,
        status=status,
        detail=detail,
        checked_at=checked_at,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[ComponentHealth.component],
        set_={
            "status": statement.excluded.status,
            "detail": statement.excluded.detail,
            "checked_at": statement.excluded.checked_at,
        },
    )
    session.execute(statement)
