"""One ingestion-and-scoring cycle: fetch from every adapter, then score every area, then
apply the alert policy to it (services/alerts, docs/adr/007-alerts-and-push.md).

Failures stay contained (docs/adr/004-ingestion.md):
- a source that fails, breaks the observation contract, or returns rows the database
  refuses is logged and skipped (its rows are undone via a savepoint); its inputs become
  missing (or stale) and the engine falls back;
- an area that cannot be scored is logged and rolled back; the other areas still are;
- an alert policy that fails for an area is logged and rolled back; its score is kept.

Each area is committed on its own, so one bad area never loses the others' work. Nothing
is pushed here: the worker's dispatch job does that, so a push failure never stops scoring.
"""

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Area, Observation, RiskScore
from app.services.alerts.policy import PolicySettings
from app.services.alerts.raising import apply_policy
from app.services.alerts.settings import policy_settings
from app.services.alerts.templates_th import ActionTemplates, get_templates
from app.services.ingestion.base import Adapter, validate_observations
from app.services.risk_engine.config import RiskConfig, get_config
from app.services.risk_engine.inputs import build_inputs
from app.services.risk_engine.scorer import compute

logger = logging.getLogger(__name__)

# How far back to ask a source on its first fetch for an area.
FIRST_FETCH_LOOKBACK = timedelta(hours=48)
# Extra history loaded for scoring beyond the longest window. (A source that stopped long
# ago is still reported as "stale", from its last-ever readings: see _last_seen.)
STALE_REPORT_MARGIN = timedelta(hours=24)

_OBSERVATION_COLUMNS = (
    "area_id",
    "source",
    "variable",
    "value",
    "observed_at",
    "is_forecast",
    "valid_for",
    "is_simulated",
)


@dataclass
class CycleReport:
    areas_scored: int = 0
    areas_failed: int = 0
    observations_stored: int = 0
    adapter_failures: int = 0
    alerts_raised: int = 0
    alerts_expired: int = 0
    # Areas whose alert policy failed (their scores are kept).
    alert_failures: int = 0


def data_version(observation_ids: Sequence[int]) -> str:
    """Short fingerprint of the observations behind a score: same ids, same version."""
    if not observation_ids:
        return "obs-none"
    joined = ",".join(str(i) for i in sorted(observation_ids))
    return "obs-" + hashlib.sha256(joined.encode()).hexdigest()[:16]


def _fetch_since(session: Session, area: Area, adapter: Adapter, now: datetime) -> datetime:
    newest = session.scalar(
        select(func.max(Observation.observed_at)).where(
            Observation.area_id == area.id,
            Observation.source == adapter.name,
            Observation.is_forecast.is_(False),
        )
    )
    return newest if newest is not None else now - FIRST_FETCH_LOOKBACK


def _store(session: Session, rows: list[Observation]) -> int:
    if not rows:
        return 0
    values = [{column: getattr(row, column) for column in _OBSERVATION_COLUMNS} for row in rows]
    statement = insert(Observation).values(values).on_conflict_do_nothing()
    # RETURNING lists only the rows actually inserted (conflicts are skipped).
    return len(session.execute(statement.returning(Observation.id)).all())


def _ingest(
    session: Session, area: Area, adapters: Sequence[Adapter], now: datetime
) -> tuple[int, int]:
    """Fetch from each adapter and store what is new. Returns (stored, failures)."""
    stored_total = 0
    failures = 0
    for adapter in adapters:
        try:
            since = _fetch_since(session, area, adapter, now)
            rows = validate_observations(adapter, area, adapter.fetch(area, since))
            # A savepoint per source: if the database refuses its rows, only they are undone.
            with session.begin_nested():
                stored = _store(session, rows)
        except Exception:
            failures += 1
            logger.warning(
                "source %s failed for area %s; scoring without it",
                adapter.name,
                area.id,
                exc_info=True,
            )
            continue
        logger.debug("source %s, area %s: %d new observations", adapter.name, area.id, stored)
        stored_total += stored
    return stored_total, failures


def _last_seen(
    session: Session, area: Area, source_order: Sequence[str]
) -> dict[tuple[str, str, bool], datetime]:
    """Newest observed_at ever stored per (source, variable, is_forecast) for the area."""
    rows = session.execute(
        select(
            Observation.source,
            Observation.variable,
            Observation.is_forecast,
            func.max(Observation.observed_at),
        )
        .where(Observation.area_id == area.id, Observation.source.in_(source_order))
        .group_by(Observation.source, Observation.variable, Observation.is_forecast)
    ).all()
    return {(source, variable, forecast): newest for source, variable, forecast, newest in rows}


def _score(
    session: Session,
    area: Area,
    source_order: Sequence[str],
    now: datetime,
    stale_after: timedelta,
    config: RiskConfig,
) -> RiskScore:
    windows = config.inputs
    longest = max(windows.rain_past_hours, windows.intensity_past_hours)
    history_start = now - timedelta(hours=longest) - max(stale_after, STALE_REPORT_MARGIN)
    observations = session.scalars(
        select(Observation).where(
            Observation.area_id == area.id,
            Observation.source.in_(source_order),
            Observation.observed_at > history_start,
        )
    ).all()
    built = build_inputs(
        observations,
        now=now,
        windows=windows,
        stale_after=stale_after,
        source_order=source_order,
        last_seen=_last_seen(session, area, source_order),
    )
    result = compute(area, built.inputs, config=config)
    components: dict[str, Any] = {**result.components, "input_sources": built.provenance}
    score = RiskScore(
        area_id=area.id,
        computed_at=now,
        valid_for=now,
        score=result.score,
        tier=result.tier,
        components=components,
        compound_flag=result.compound_flag,
        engine_version=result.engine_version,
        data_version=data_version(built.observation_ids),
        # Iron rule 2: simulated if the area or any observation behind the score is.
        is_simulated=area.is_simulated or built.is_simulated,
    )
    session.add(score)
    return score


def _apply_alerts(
    session: Session,
    area_id: int,
    score: RiskScore,
    *,
    now: datetime,
    settings: PolicySettings,
    templates: ActionTemplates,
    report: CycleReport,
) -> None:
    """Run the alert policy for a freshly committed score, in its own transaction."""
    try:
        area = session.get(Area, area_id)
        if area is None:
            return
        outcome = apply_policy(
            session, area, score, now=now, settings=settings, templates=templates
        )
        session.commit()
    except Exception:
        session.rollback()
        report.alert_failures += 1
        logger.exception("alert policy failed for area %s; its score is kept", area_id)
        return
    report.alerts_expired += len(outcome.expired)
    if outcome.expired:
        logger.info("area %s: alert(s) %s expired", area_id, list(outcome.expired))
    new = outcome.decision.raise_alert
    if outcome.raised is not None and new is not None:
        report.alerts_raised += 1
        alert = outcome.raised
        if new.status == "pending_review":
            logger.warning(
                "area %s: %s alert %d is waiting for review (%s): "
                "python -m app.scripts.alerts approve %d",
                area_id,
                alert.tier,
                alert.id,
                ", ".join(new.review_reasons),
                alert.id,
            )
        else:
            logger.info("area %s: %s alert %d raised and sent", area_id, alert.tier, alert.id)
    if outcome.decision.suppressed_by_cooldown:
        logger.info(
            "area %s: no new %s alert, one was raised within the cooldown",
            area_id,
            outcome.decision.suppressed_by_cooldown,
        )


def run_cycle(
    session: Session,
    adapters: Sequence[Adapter],
    *,
    now: datetime,
    stale_after: timedelta,
    config: RiskConfig | None = None,
    raise_alerts: bool = True,
    alert_policy: PolicySettings | None = None,
    templates: ActionTemplates | None = None,
) -> CycleReport:
    """Fetch and score every area once, committing area by area.

    With `raise_alerts` (the default) the alert policy runs after each area's score:
    `alert_policy` defaults to the settings in .env and the tiers in `config`, `templates`
    to data/seed/action_templates_th.yaml.
    """
    if now.utcoffset() is None:
        raise ValueError("now must carry a time zone")
    if config is None:
        config = get_config()
    policy: PolicySettings | None = None
    if raise_alerts:
        policy = alert_policy or policy_settings(get_settings(), config)
        templates = templates or get_templates()
    source_order = [adapter.name for adapter in adapters]
    report = CycleReport()
    area_ids = list(session.scalars(select(Area.id).order_by(Area.id)))
    session.rollback()  # end the read-only transaction before the per-area ones

    for area_id in area_ids:
        try:
            area = session.get(Area, area_id)
            if area is None:  # deleted since the list was read
                continue
            stored, failures = _ingest(session, area, adapters, now)
            score = _score(session, area, source_order, now, stale_after, config)
            session.commit()
        except Exception:
            session.rollback()
            report.areas_failed += 1
            logger.exception("area %s could not be scored; other areas continue", area_id)
            continue
        report.areas_scored += 1
        report.observations_stored += stored
        report.adapter_failures += failures
        logger.info(
            "area %s: score %d (%s)%s, %d new observations",
            area_id,
            score.score,
            score.tier,
            ", simulated" if score.is_simulated else "",
            stored,
        )
        if policy is not None and templates is not None:
            _apply_alerts(
                session,
                area_id,
                score,
                now=now,
                settings=policy,
                templates=templates,
                report=report,
            )
    logger.info(
        "cycle done: %d areas scored, %d failed, %d new observations, %d source failures, "
        "%d alerts raised, %d expired, %d alert failures",
        report.areas_scored,
        report.areas_failed,
        report.observations_stored,
        report.adapter_failures,
        report.alerts_raised,
        report.alerts_expired,
        report.alert_failures,
    )
    return report
