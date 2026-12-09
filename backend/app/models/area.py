from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import CheckConstraint, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Area(Base):
    """A tambon: the unit that receives a risk score."""

    __tablename__ = "area"
    __table_args__ = (
        CheckConstraint("cn > 0 AND cn <= 100", name="cn_range"),
        CheckConstraint("soil_group IN ('A', 'B', 'C', 'D')", name="soil_group_valid"),
        CheckConstraint("elevation_pctile BETWEEN 0 AND 1", name="elevation_pctile_range"),
        CheckConstraint("drain_capacity_mm_hr > 0", name="drain_capacity_positive"),
        CheckConstraint("bank_height_m > 0", name="bank_height_positive"),
        CheckConstraint("exposure BETWEEN 0 AND 1", name="exposure_range"),
    )

    # Supplied by the seed data (real tambons use their official code), never generated,
    # so that the same tambon has the same id in every environment.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name_th: Mapped[str]
    district_th: Mapped[str]
    province_th: Mapped[str]
    geom: Mapped[WKBElement] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))
    cn: Mapped[float]
    soil_group: Mapped[str]
    elevation_pctile: Mapped[float]
    drain_capacity_mm_hr: Mapped[float]
    bank_height_m: Mapped[float]
    exposure: Mapped[float]
    tide_station_id: Mapped[str | None]
    canal_station_id: Mapped[str | None]
    # No default on purpose: whoever writes an area must say whether it is real.
    is_simulated: Mapped[bool]
