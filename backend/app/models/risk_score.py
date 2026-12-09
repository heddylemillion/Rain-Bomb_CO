from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RiskScore(Base):
    """A score computed by the Risk Engine for one area at one point in time."""

    __tablename__ = "risk_score"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("tier IN ('low', 'medium', 'high')", name="tier_valid"),
        Index("ix_risk_score_area_computed_at", "area_id", "computed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    area_id: Mapped[int] = mapped_column(ForeignKey("area.id"))
    computed_at: Mapped[datetime]
    valid_for: Mapped[datetime]
    score: Mapped[int] = mapped_column(SmallInteger)
    tier: Mapped[str]
    # Value of every factor behind the score, so the UI and the chatbot can explain it.
    components: Mapped[dict[str, Any]] = mapped_column(JSONB)
    compound_flag: Mapped[bool]
    engine_version: Mapped[str]
    data_version: Mapped[str]
    is_simulated: Mapped[bool]
