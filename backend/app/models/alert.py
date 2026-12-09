from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Alert(Base):
    """A warning raised for an area from one risk score."""

    __tablename__ = "alert"
    __table_args__ = (
        # Only the two warning levels raise an alert; a low score never does.
        CheckConstraint("tier IN ('medium', 'high')", name="tier_valid"),
        CheckConstraint(
            "status IN ('pending_review', 'sent', 'cancelled', 'expired')", name="status_valid"
        ),
        Index("ix_alert_area_created_at", "area_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area.id"))
    risk_score_id: Mapped[int] = mapped_column(ForeignKey("risk_score.id"))
    tier: Mapped[str]
    message_th: Mapped[str]
    status: Mapped[str]
    # No delete action on purpose: who approved an urgent alert is part of its record, so
    # an admin who approved one cannot simply be deleted.
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("admin_user.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]


class AlertAck(Base):
    """One acknowledgement of an alert by a push subscription."""

    __tablename__ = "alert_ack"
    __table_args__ = (
        # A subscription acknowledges an alert at most once.
        UniqueConstraint("alert_id", "subscription_id"),
        Index("ix_alert_ack_subscription_id", "subscription_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alert.id", ondelete="CASCADE"))
    # Becomes NULL when an expired subscription is deleted. The acknowledgement itself
    # stays, because the acknowledgement statistics still count it.
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("push_subscription.id", ondelete="SET NULL")
    )
    acked_at: Mapped[datetime] = mapped_column(server_default=func.now())
