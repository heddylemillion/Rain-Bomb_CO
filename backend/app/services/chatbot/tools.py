"""Read-only chatbot tools backed by Risk Engine records, observations and reviewed templates."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Area, Observation, RiskScore
from app.services import risk_view
from app.services.alerts.templates_th import get_templates, local_time
from app.services.chatbot.rag.retriever import search_knowledge


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _invalid_area() -> dict[str, Any]:
    return {"status": "unavailable", "message": "ต้องระบุรหัสตำบลที่ถูกต้อง"}


def _area_exists(db: Session, area_id: object) -> bool:
    return (
        isinstance(area_id, int)
        and not isinstance(area_id, bool)
        and area_id > 0
        and db.scalar(select(Area.id).where(Area.id == area_id)) is not None
    )


def _get_risk(db: Session, area_id: object, *, now: datetime) -> dict[str, Any]:
    if not _area_exists(db, area_id):
        return _invalid_area()
    assert isinstance(area_id, int)
    row = db.execute(
        select(RiskScore, Area.name_th)
        .join(Area, Area.id == RiskScore.area_id)
        .where(RiskScore.area_id == area_id, RiskScore.id.in_(risk_view.latest_score_ids()))
    ).first()
    if row is None:
        return {"status": "unavailable", "message": "ตำบลนี้ยังไม่มีคะแนนความเสี่ยง"}
    score, name_th = row
    result = risk_view.summarize(
        score,
        name_th,
        now,
        timedelta(minutes=get_settings().stale_threshold_minutes),
    ).model_dump(mode="json")
    result["data_version"] = score.data_version
    result["components"] = score.components
    result["updated_at_time"] = local_time(score.computed_at)
    result["status"] = "stale" if result["is_stale"] else "ok"
    return result


def _get_forecast(db: Session, area_id: object, *, now: datetime) -> dict[str, Any]:
    if not _area_exists(db, area_id):
        return _invalid_area()
    assert isinstance(area_id, int)
    rows = db.scalars(
        select(Observation)
        .where(
            Observation.area_id == area_id,
            Observation.variable == "rain_mm",
            Observation.is_forecast.is_(True),
            Observation.valid_for.is_not(None),
            Observation.valid_for >= now,
        )
        .order_by(Observation.valid_for)
        .limit(24)
    ).all()
    if not rows:
        return {"status": "unavailable", "message": "ยังไม่มีข้อมูลพยากรณ์ฝนของตำบลนี้"}
    threshold = timedelta(minutes=get_settings().stale_threshold_minutes)
    is_stale = any(now - row.observed_at > threshold for row in rows)
    return {
        "status": "stale" if is_stale else "ok",
        "is_stale": is_stale,
        "is_simulated": any(row.is_simulated for row in rows),
        "items": [
            {
                "value": row.value,
                "variable": row.variable,
                "observed_at": _iso(row.observed_at),
                "observed_at_time": local_time(row.observed_at),
                "valid_for": _iso(row.valid_for) if row.valid_for is not None else None,
                "valid_for_time": local_time(row.valid_for) if row.valid_for is not None else None,
                "is_simulated": row.is_simulated,
            }
            for row in rows
        ],
    }


def _get_canal_level(db: Session, area_id: object, *, now: datetime) -> dict[str, Any]:
    if not _area_exists(db, area_id):
        return _invalid_area()
    assert isinstance(area_id, int)
    row = db.scalars(
        select(Observation)
        .where(
            Observation.area_id == area_id,
            Observation.variable == "canal_level_m",
            Observation.is_forecast.is_(False),
        )
        .order_by(Observation.observed_at.desc())
        .limit(1)
    ).first()
    if row is None:
        return {"status": "unavailable", "message": "ยังไม่มีข้อมูลระดับน้ำคลองของตำบลนี้"}
    is_stale = now - row.observed_at > timedelta(minutes=get_settings().stale_threshold_minutes)
    return {
        "status": "stale" if is_stale else "ok",
        "value": row.value,
        "variable": row.variable,
        "observed_at": _iso(row.observed_at),
        "updated_at_time": local_time(row.observed_at),
        "is_stale": is_stale,
        "is_simulated": row.is_simulated,
    }


def _get_action_template(arguments: dict[str, object]) -> dict[str, Any]:
    tier = arguments.get("tier")
    user_type = arguments.get("user_type", "general")
    if tier not in ("medium", "high") or not isinstance(user_type, str):
        return {"status": "unavailable", "message": "ระดับหรือประเภทผู้ใช้ไม่ถูกต้อง"}
    templates = get_templates()
    return {
        "status": "ok",
        "tier": tier,
        "user_type": user_type,
        "review_status": templates.review_status,
        "actions": list(templates.actions(tier, user_type)),
    }


def execute_tool(
    name: str,
    arguments: dict[str, object],
    *,
    db: Session,
    now: datetime,
) -> dict[str, Any]:
    """Execute one named read-only tool and return a JSON-serializable result."""
    if name == "get_risk":
        return _get_risk(db, arguments.get("area_id"), now=now)
    if name == "get_forecast":
        return _get_forecast(db, arguments.get("area_id"), now=now)
    if name == "get_canal_level":
        return _get_canal_level(db, arguments.get("area_id"), now=now)
    if name == "get_action_template":
        return _get_action_template(arguments)
    if name == "find_shelter":
        return {
            "status": "unavailable",
            "message": "ยังไม่มีชุดข้อมูลศูนย์พักพิงที่ผ่านการตรวจสอบ",
            "items": [],
        }
    if name == "search_knowledge":
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            return {"status": "unavailable", "message": "ต้องระบุคำค้น"}
        return search_knowledge(db, query.strip(), now=now)
    return {"status": "unavailable", "message": f"ไม่รู้จักเครื่องมือ {name}"}
