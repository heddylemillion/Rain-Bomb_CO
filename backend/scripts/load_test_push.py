"""Load test for pushing an urgent alert to all subscribers in a pilot tambon.

Uses a fake PushSender so no real push service is ever contacted, and strictly refuses to run
against any database whose name does not end with `_test`.

Usage:
    cd backend && POSTGRES_DB=rainburst_test uv run python scripts/load_test_push.py \
        --subscribers 1000 --area-id 990101 --max-seconds 60
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.db import get_engine  # noqa: E402
from app.models import Alert, AlertAck, AlertDelivery, Area, PushSubscription, RiskScore  # noqa: E402
from app.scripts.seed import DATA_DIR, load_cn_table, load_tambons, seed_areas  # noqa: E402
from app.services.alerts.dispatcher import DeliverySettings, dispatch  # noqa: E402
from app.services.alerts.policy import PolicySettings  # noqa: E402
from app.services.alerts.templates_th import get_templates  # noqa: E402
from app.services.alerts.webpush import PushResult, PushTarget, Urgency  # noqa: E402

# Valid P-256 uncompressed public key + auth secret used strictly for synthetic rows.
_SAMPLE_P256DH = (
    "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
)
_SAMPLE_AUTH = "90JfksiTGKEQ8Ew6nsQOdQ"


class FakeLoadSender:
    """In-memory PushSender that measures per-call latency without network I/O."""

    def __init__(
        self,
        *,
        latency_ms: float = 0.0,
        failure_every: int = 0,
        gone_every: int = 0,
    ) -> None:
        self.latency_s = latency_ms / 1000.0
        self.failure_every = failure_every
        self.gone_every = gone_every
        self.calls = 0
        self.latencies_ms: list[float] = []

    def send(
        self,
        target: PushTarget,
        payload: str,
        *,
        urgency: Urgency,
        ttl: int,
        topic: str | None = None,
    ) -> PushResult:
        del target, payload, urgency, ttl, topic
        started = time.perf_counter()
        self.calls += 1
        if self.latency_s > 0:
            time.sleep(self.latency_s)
        if self.gone_every > 0 and self.calls % self.gone_every == 0:
            result = PushResult(outcome="gone", status_code=410)
        elif self.failure_every > 0 and self.calls % self.failure_every == 0:
            result = PushResult(outcome="failed", status_code=503, detail="synthetic failure")
        else:
            result = PushResult(outcome="sent", status_code=201)
        self.latencies_ms.append((time.perf_counter() - started) * 1000.0)
        return result


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def run_load_test(
    *,
    subscribers: int,
    area_id: int,
    latency_ms: float,
    failure_every: int,
    gone_every: int,
    max_seconds: float | None,
) -> dict[str, object]:
    engine = get_engine()
    db_name = str(engine.url.database)
    if not db_name.endswith("_test"):
        raise RuntimeError(
            f"Refusing to run load test against {db_name!r}: database name must end with '_test'"
        )

    prefix = f"https://fcm.googleapis.com/fcm/send/loadtest-{uuid4().hex}-"
    now = datetime.now(UTC)
    created_score_id: int | None = None
    created_alert_id: int | None = None
    seeded_here = False

    with Session(engine) as session:
        try:
            area = session.get(Area, area_id)
            if area is None:
                seed_areas(
                    session,
                    load_tambons(DATA_DIR / "pilot_tambon.geojson"),
                    load_cn_table(DATA_DIR / "cn_table.csv"),
                )
                session.commit()
                seeded_here = True
                area = session.get(Area, area_id)
            if area is None:
                raise RuntimeError(f"Area {area_id} does not exist even after seeding")

            score = RiskScore(
                area_id=area_id,
                computed_at=now,
                valid_for=now,
                score=92,
                tier="high",
                components={"missing_inputs": [], "load_test": True},
                compound_flag=True,
                engine_version="rules-1.1.0",
                data_version="load-test",
                is_simulated=True,
            )
            session.add(score)
            session.flush()
            created_score_id = score.id

            alert = Alert(
                area_id=area_id,
                risk_score_id=score.id,
                tier="high",
                message_th="load test alert",
                status="sent",
                approved_by=None,
                created_at=now,
                sent_at=now,
            )
            session.add(alert)
            session.flush()
            created_alert_id = alert.id

            session.add_all(
                [
                    PushSubscription(
                        endpoint=f"{prefix}{idx}",
                        p256dh=_SAMPLE_P256DH,
                        auth=_SAMPLE_AUTH,
                        area_ids=[area_id],
                    )
                    for idx in range(subscribers)
                ]
            )
            session.commit()

            sender = FakeLoadSender(
                latency_ms=latency_ms,
                failure_every=failure_every,
                gone_every=gone_every,
            )
            settings = DeliverySettings(
                policy=PolicySettings(
                    medium_min=40,
                    high_min=70,
                    cooldown=timedelta(minutes=60),
                    hysteresis_points=5,
                    urgent_requires_approval=True,
                    ack_resend=timedelta(minutes=10),
                    max_resends=3,
                ),
                ttl_seconds=3600,
                allowed_hosts=("fcm.googleapis.com",),
            )
            started = time.perf_counter()
            report = dispatch(
                session,
                sender,
                now=now,
                settings=settings,
                templates=get_templates(),
            )
            elapsed = time.perf_counter() - started
            throughput = (sender.calls / elapsed) if elapsed > 0 else 0.0
            remaining_sub_count = len(
                session.scalars(
                    select(PushSubscription.id).where(PushSubscription.endpoint.like(f"{prefix}%"))
                ).all()
            )
            summary: dict[str, object] = {
                "area_id": area_id,
                "subscribers": subscribers,
                "calls": sender.calls,
                "sent": report.sent,
                "failed": report.failed,
                "gone_deleted": report.gone,
                "remaining_subscriptions": remaining_sub_count,
                "elapsed_seconds": round(elapsed, 4),
                "throughput_per_second": round(throughput, 2),
                "sender_latency_ms_p50": _percentile(sender.latencies_ms, 50),
                "sender_latency_ms_p95": _percentile(sender.latencies_ms, 95),
                "sender_latency_ms_p99": _percentile(sender.latencies_ms, 99),
                "slo_max_seconds": max_seconds,
                "slo_passed": (max_seconds is None) or (elapsed <= max_seconds),
            }
            return summary
        finally:
            session.rollback()
            if created_alert_id is not None:
                session.execute(delete(AlertAck).where(AlertAck.alert_id == created_alert_id))
                session.execute(
                    delete(AlertDelivery).where(AlertDelivery.alert_id == created_alert_id)
                )
                session.execute(delete(Alert).where(Alert.id == created_alert_id))
            if created_score_id is not None:
                session.execute(delete(RiskScore).where(RiskScore.id == created_score_id))
            session.execute(
                delete(PushSubscription).where(PushSubscription.endpoint.like(f"{prefix}%"))
            )
            if seeded_here:
                session.execute(delete(Area))
            session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subscribers", type=int, default=500)
    parser.add_argument("--area-id", type=int, default=990101)
    parser.add_argument("--latency-ms", type=float, default=0.0)
    parser.add_argument("--failure-every", type=int, default=0)
    parser.add_argument("--gone-every", type=int, default=0)
    parser.add_argument("--max-seconds", type=float, default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.subscribers <= 0:
        print("ERROR: --subscribers must be positive", file=sys.stderr)
        return 2
    summary = run_load_test(
        subscribers=args.subscribers,
        area_id=args.area_id,
        latency_ms=args.latency_ms,
        failure_every=args.failure_every,
        gone_every=args.gone_every,
        max_seconds=args.max_seconds,
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    print(rendered)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0 if summary["slo_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
