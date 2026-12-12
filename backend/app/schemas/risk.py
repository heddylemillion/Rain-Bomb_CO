"""Risk scores: the latest per area, one area in full, and an area's history."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ResponseMeta

Tier = Literal["low", "medium", "high"]


# --- components: the stored explanation of a score (docs/RISK_METHOD.md section 7) -----------


class _Open(BaseModel):
    # Keys added by a later engine version still come through, untyped.
    model_config = ConfigDict(extra="allow")


class FactorComponent(_Open):
    value: float = Field(description="Factor after clipping, 0-1")
    weight: float
    contribution: float = Field(description="weight x value")
    source: Literal["observed", "fallback", "area"]


class CompoundComponent(_Open):
    evaluated: bool = Field(description="False when tide_pctile or the drainage ratio was missing")
    triggered: bool
    bonus: int
    tide_pctile: float | None
    tide_pctile_min: float
    drainage_ratio: float | None
    drainage_ratio_min: float


class TierThresholds(_Open):
    medium_min: int
    high_min: int


class RejectedInput(_Open):
    input: str
    value: str
    reason: str


class InputSource(_Open):
    """Where one input came from (written by the worker). Other keys depend on the input:
    source, issued_at, valid_for, observed_at, and for rain `observed` / `forecast`."""

    status: Literal["ok", "stale", "no_data"]
    is_simulated: bool


class RiskComponents(_Open):
    """Every value behind a score, so that it can be explained without recomputing."""

    engine_version: str
    inputs: dict[str, float | None] = Field(description="Inputs as used; null = missing")
    area: dict[str, float] = Field(description="Area parameters used")
    derived: dict[str, float | None] = Field(description="Intermediate values, unclipped")
    factors: dict[str, FactorComponent]
    hazard: float
    exposure_multiplier: float
    base_score: int = Field(description="Score before the compound bonus")
    compound: CompoundComponent
    score: int
    max_score: int
    capped: bool
    tiers: TierThresholds
    missing_inputs: list[str]
    rejected_inputs: list[RejectedInput]
    input_sources: dict[str, InputSource] = Field(default_factory=dict)


# --- responses -------------------------------------------------------------------------------


class RiskSummary(ResponseMeta):
    """The latest score of one area."""

    area_id: int
    name_th: str
    score: int = Field(description="0-100, from the Risk Engine only")
    tier: Tier
    computed_at: datetime = Field(
        description="When the Risk Engine computed this score",
        examples=["2026-12-12T08:30:00Z"],
    )
    valid_for: datetime
    compound_flag: bool = Field(description="High tide and overloaded drains at the same time")
    is_simulated: bool = Field(
        description="Built from simulated data: show 'ข้อมูลจำลอง'", examples=[True, False]
    )
    is_stale: bool = Field(
        description="Show 'ข้อมูลล่าช้า': the score is older than STALE_THRESHOLD_MINUTES, "
        "or some of its inputs were stale"
    )
    stale_inputs: list[str] = Field(description="Inputs whose newest data was too old")
    missing_inputs: list[str] = Field(
        description="Inputs scored with a fallback (stale, never available or rejected)"
    )
    engine_version: str


class RiskDetail(RiskSummary):
    """The latest score of one area, with everything behind it."""

    data_version: str = Field(description="Fingerprint of the observations used")
    components: RiskComponents


class RiskLatestResponse(ResponseMeta):
    """The latest score of every area (for the map)."""

    checked_at: datetime
    stale_threshold_minutes: int
    items: list[RiskSummary]
    areas_without_score: list[int] = Field(description="Areas the worker has not scored yet")


class RiskHistoryItem(ResponseMeta):
    """One past score. Its age is expected (it is history), so there is no is_stale here:
    stale_inputs says whether the data was already stale when it was computed."""

    computed_at: datetime = Field(
        description="When the Risk Engine computed this historical score",
        examples=["2026-12-12T08:30:00Z"],
    )
    valid_for: datetime
    score: int
    tier: Tier
    compound_flag: bool
    is_simulated: bool = Field(examples=[True, False])
    engine_version: str
    stale_inputs: list[str] = Field(description="Inputs that were stale when it was computed")
    missing_inputs: list[str] = Field(description="Inputs scored with a fallback")


class RiskHistory(ResponseMeta):
    """An area's scores over a time window, oldest first."""

    area_id: int
    hours: int
    since: datetime
    until: datetime
    items: list[RiskHistoryItem]
