from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    SmallInteger,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CommunityReport(Base):
    """A resident's "flooded / not flooded" report. It carries no name and no phone number."""

    __tablename__ = "community_report"
    __table_args__ = (
        CheckConstraint("depth_cm >= 0", name="depth_not_negative"),
        CheckConstraint("lat BETWEEN -90 AND 90", name="lat_range"),
        CheckConstraint("lon BETWEEN -180 AND 180", name="lon_range"),
        CheckConstraint("(lat IS NULL) = (lon IS NULL)", name="lat_lon_together"),
        Index("ix_community_report_area_created_at", "area_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area.id"))
    # No delete action on purpose: reports linked to an alert become training labels.
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alert.id"))
    flooded: Mapped[bool]
    depth_cm: Mapped[int | None] = mapped_column(SmallInteger)
    photo_url: Mapped[str | None]
    # Three decimals (about 100 m) is all the column can hold: the privacy rule on report
    # coordinates is enforced by the database as well as by the code that writes them.
    lat: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    lon: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    verified: Mapped[bool] = mapped_column(server_default=false())
