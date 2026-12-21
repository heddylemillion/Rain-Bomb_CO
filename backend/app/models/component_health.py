from datetime import datetime
from typing import Literal

from sqlalchemy import CheckConstraint, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

HealthComponent = Literal["scheduler", "llm", "push"]
HealthState = Literal["ok", "degraded", "down"]
HealthDetail = Literal["healthy", "failed", "provider_error", "dispatch_error", "not_configured"]


class ComponentHealth(Base):
    """The latest cached health result for a process or external provider."""

    __tablename__ = "component_health"
    __table_args__ = (
        CheckConstraint(
            "component IN ('scheduler', 'llm', 'push')", name="component_valid"
        ),
        CheckConstraint("status IN ('ok', 'degraded', 'down')", name="status_valid"),
        CheckConstraint(
            "detail IN ('healthy', 'failed', 'provider_error', 'dispatch_error', "
            "'not_configured')",
            name="detail_valid",
        ),
    )

    component: Mapped[HealthComponent] = mapped_column(Text, primary_key=True)
    status: Mapped[HealthState] = mapped_column(Text)
    detail: Mapped[HealthDetail] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())
