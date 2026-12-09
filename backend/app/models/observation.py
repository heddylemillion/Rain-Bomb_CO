from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Observation(Base):
    """One measured or forecast value for an area, from any source (adapters, sensors)."""

    __tablename__ = "observation"
    __table_args__ = (
        Index("ix_observation_area_variable_time", "area_id", "variable", "observed_at"),
        # One row per reading: fetching overlapping time ranges again inserts nothing new.
        # valid_for is NULL for observed values, so NULLs must count as equal here.
        Index(
            "uq_observation_reading",
            "area_id",
            "source",
            "variable",
            "observed_at",
            "valid_for",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area.id"))
    source: Mapped[str]
    # Open set (rain_mm, tide_m, canal_level_m, ...): new variables need no migration.
    variable: Mapped[str]
    value: Mapped[float]
    observed_at: Mapped[datetime]
    is_forecast: Mapped[bool]
    # For a forecast, the time the value is predicted for.
    valid_for: Mapped[datetime | None]
    is_simulated: Mapped[bool]
