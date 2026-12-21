"""Load test for pushing an urgent alert to all subscribers in a pilot tambon.

Uses a fake PushSender so no real push service is ever contacted, and strictly refuses to run
unless the live PostgreSQL address, port, database name and `ops_environment` marker match an
explicit test/staging allowlist. Production is always refused.

Usage:
    cd backend && uv run python scripts/load_test_push.py \
        --target-config data/load_test_targets.json --environment test \
        --subscribers 1000 --area-id 990101 --max-seconds 60
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import re
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import delete, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.db import get_engine  # noqa: E402
from app.models import Alert, AlertAck, AlertDelivery, Area, PushSubscription, RiskScore  # noqa: E402
from app.services.alerts.dispatcher import DeliverySettings, dispatch  # noqa: E402
from app.services.alerts.policy import PolicySettings  # noqa: E402
from app.services.alerts.templates_th import get_templates  # noqa: E402
from app.services.alerts.webpush import PushResult, PushTarget, Urgency  # noqa: E402

# Valid P-256 uncompressed public key + auth secret used strictly for synthetic rows.
_SAMPLE_P256DH = (
    "BNXkhwwHDiDEdH3DLSg8C5Agq1zElIvPDXTodZnJW4epEa7scO7TPs3ctVCT0WV05IOZSxOG2dnDSAjI02tML6Q"
)
_SAMPLE_AUTH = "90JfksiTGKEQ8Ew6nsQOdQ"
_ENVIRONMENTS = ("test", "staging", "production")


@dataclass(frozen=True)
class AllowedDatabase:
    address: ipaddress.IPv4Network | ipaddress.IPv6Network
    port: int
    database: str


@dataclass(frozen=True)
class DatabaseIdentity:
    address: ipaddress.IPv4Address | ipaddress.IPv6Address
    port: int
    database: str
    environment: str


def load_target_allowlist(path: Path) -> dict[str, tuple[AllowedDatabase, ...]]:
    """Load exact database address, port and name allowlists for each environment."""
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) != set(_ENVIRONMENTS):
        raise ValueError(f"target config must define exactly: {', '.join(_ENVIRONMENTS)}")
    targets: dict[str, tuple[AllowedDatabase, ...]] = {}
    for environment in _ENVIRONMENTS:
        rows = config[environment]
        if not isinstance(rows, list):
            raise ValueError(f"{environment} target allowlist must be a list")
        allowed: list[AllowedDatabase] = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or set(row) != {"address", "port", "database"}
                or not isinstance(row["address"], str)
                or not isinstance(row["port"], int)
                or isinstance(row["port"], bool)
                or not 1 <= row["port"] <= 65535
                or not isinstance(row["database"], str)
                or not row["database"]
            ):
                raise ValueError(f"invalid {environment} database target entry")
            network = ipaddress.ip_network(row["address"], strict=False)
            if network.prefixlen == 0:
                raise ValueError("database target addresses must not allow every IP")
            allowed.append(
                AllowedDatabase(
                    address=network,
                    port=row["port"],
                    database=row["database"],
                )
            )
        targets[environment] = tuple(allowed)
    return targets


def validate_database_identity(
    environment: str,
    identity: DatabaseIdentity,
    targets: dict[str, tuple[AllowedDatabase, ...]],
) -> None:
    """Refuse production and require both the marker and an exact target allowlist match."""
    if environment == "production":
        raise RuntimeError("Production is never an allowed load-test target")
    if environment not in ("test", "staging"):
        raise RuntimeError("Load-test environment must be test or staging")
    if identity.environment != environment:
        raise RuntimeError(
            f"Database marker is {identity.environment!r}, not requested {environment!r}"
        )
    if not any(
        target.address.version == identity.address.version
        and identity.address in target.address
        and target.port == identity.port
        and target.database == identity.database
        for target in targets[environment]
    ):
        raise RuntimeError(
            "Connected database address, port and name are not in the target allowlist"
        )


def verify_database_target(
    engine: Engine,
    environment: str,
    targets: dict[str, tuple[AllowedDatabase, ...]],
) -> DatabaseIdentity:
    if environment == "production":
        raise RuntimeError("Production is never an allowed load-test target")
    with engine.connect() as connection:
        address, port, database = connection.execute(
            text(
                "SELECT inet_server_addr()::text, inet_server_port(), current_database()"
            )
        ).one()
        markers = connection.execute(
            text("SELECT environment FROM ops_environment")
        ).scalars().all()
    if address is None or len(markers) != 1:
        raise RuntimeError("Database address and one ops_environment marker are required")
    identity = DatabaseIdentity(
        address=ipaddress.ip_address(address),
        port=int(port),
        database=str(database),
        environment=str(markers[0]),
    )
    validate_database_identity(environment, identity, targets)
    return identity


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


def cleanup_load_test_run(session: Session, run_id: str) -> None:
    """Delete only records tagged with this run ID; never remove areas or user rows."""
    score_ids = select(RiskScore.id).where(
        RiskScore.components.contains({"load_test_run_id": run_id})
    )
    alert_ids = select(Alert.id).where(Alert.risk_score_id.in_(score_ids))
    session.execute(delete(AlertAck).where(AlertAck.alert_id.in_(alert_ids)))
    session.execute(delete(AlertDelivery).where(AlertDelivery.alert_id.in_(alert_ids)))
    session.execute(delete(Alert).where(Alert.id.in_(alert_ids)))
    session.execute(delete(RiskScore).where(RiskScore.id.in_(score_ids)))
    session.execute(
        delete(PushSubscription).where(
            PushSubscription.endpoint.like(f"%/loadtest-{run_id}-%")
        )
    )


def cleanup_existing_run(run_id: str, environment: str, target_config: Path) -> None:
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("run ID must be 32 lowercase hexadecimal characters")
    targets = load_target_allowlist(target_config)
    engine = get_engine()
    verify_database_target(engine, environment, targets)
    with Session(engine) as session:
        cleanup_load_test_run(session, run_id)
        session.commit()


def run_load_test(
    *,
    subscribers: int,
    area_id: int,
    latency_ms: float,
    failure_every: int,
    gone_every: int,
    max_seconds: float | None,
    environment: str,
    target_config: Path,
    run_id: str,
) -> dict[str, object]:
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("run ID must be 32 lowercase hexadecimal characters")
    targets = load_target_allowlist(target_config)
    engine = get_engine()
    identity = verify_database_target(engine, environment, targets)
    print(f"load-test run_id={run_id}", file=sys.stderr, flush=True)

    prefix = f"https://fcm.googleapis.com/fcm/send/loadtest-{run_id}-"
    now = datetime.now(UTC)

    with Session(engine) as session:
        try:
            area = session.get(Area, area_id)
            if area is None:
                raise RuntimeError(f"Area {area_id} does not exist")

            score = RiskScore(
                area_id=area_id,
                computed_at=now,
                valid_for=now,
                score=92,
                tier="high",
                components={
                    "missing_inputs": [],
                    "load_test": True,
                    "load_test_run_id": run_id,
                },
                compound_flag=True,
                engine_version="rules-1.1.0",
                data_version="load-test",
                is_simulated=True,
            )
            session.add(score)
            session.flush()

            alert = Alert(
                area_id=area_id,
                risk_score_id=score.id,
                tier="high",
                message_th=f"load-test:{run_id}",
                status="sent",
                approved_by=None,
                created_at=now,
                sent_at=now,
            )
            session.add(alert)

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
            alert_id = alert.id
            subscription_ids = set(
                session.scalars(
                    select(PushSubscription.id).where(
                        PushSubscription.endpoint.like(f"{prefix}%")
                    )
                )
            )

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
                alert_ids={alert_id},
                subscription_ids=subscription_ids,
            )
            elapsed = time.perf_counter() - started
            throughput = (sender.calls / elapsed) if elapsed > 0 else 0.0
            remaining_sub_count = len(
                session.scalars(
                    select(PushSubscription.id).where(PushSubscription.endpoint.like(f"{prefix}%"))
                ).all()
            )
            summary: dict[str, object] = {
                "run_id": run_id,
                "environment": identity.environment,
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
            cleanup_load_test_run(session, run_id)
            session.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subscribers", type=int, default=500)
    parser.add_argument("--area-id", type=int, default=990101)
    parser.add_argument("--latency-ms", type=float, default=0.0)
    parser.add_argument("--failure-every", type=int, default=0)
    parser.add_argument("--gone-every", type=int, default=0)
    parser.add_argument("--max-seconds", type=float, default=None)
    parser.add_argument("--environment", choices=_ENVIRONMENTS, required=True)
    parser.add_argument("--target-config", type=Path, required=True)
    parser.add_argument("--run-id", default=uuid4().hex)
    parser.add_argument("--cleanup-run-id", default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args(argv)

    if (
        args.subscribers <= 0
        or args.latency_ms < 0
        or args.failure_every < 0
        or args.gone_every < 0
        or not math.isfinite(args.latency_ms)
        or (
            args.max_seconds is not None
            and (args.max_seconds < 0 or not math.isfinite(args.max_seconds))
        )
    ):
        print(
            "ERROR: numeric load-test values must be non-negative and subscribers positive",
            file=sys.stderr,
        )
        return 2
    if args.cleanup_run_id is not None:
        try:
            cleanup_existing_run(
                args.cleanup_run_id, args.environment, args.target_config
            )
        except (OSError, ValueError, RuntimeError) as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        print(f"Cleaned up load-test run {args.cleanup_run_id}")
        return 0
    summary = run_load_test(
        subscribers=args.subscribers,
        area_id=args.area_id,
        latency_ms=args.latency_ms,
        failure_every=args.failure_every,
        gone_every=args.gone_every,
        max_seconds=args.max_seconds,
        environment=args.environment,
        target_config=args.target_config,
        run_id=args.run_id,
    )
    rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    print(rendered)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0 if summary["slo_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
