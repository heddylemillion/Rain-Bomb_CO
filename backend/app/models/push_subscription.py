from datetime import datetime

from sqlalchemy import BigInteger, Identity, Index, Integer, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PushSubscription(Base):
    """A browser's Web Push subscription and the areas it wants alerts for."""

    __tablename__ = "push_subscription"
    __table_args__ = (
        # GIN: "which subscriptions follow area X" is an array-contains lookup.
        Index("ix_push_subscription_area_ids", "area_ids", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    endpoint: Mapped[str] = mapped_column(unique=True)
    p256dh: Mapped[str]
    auth: Mapped[str]
    area_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_success_at: Mapped[datetime | None]
