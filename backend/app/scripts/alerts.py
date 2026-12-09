"""Review and push alerts from the command line, until the admin dashboard (Phase 8):

    python -m app.scripts.alerts list [--all]   alerts waiting for review and in force
                                                (--all: the latest of every status)
    python -m app.scripts.alerts approve ID     pending_review -> sent; pushed within a minute
                                                by the worker (or run `dispatch`)
    python -m app.scripts.alerts cancel ID      stop an alert waiting or in force
    python -m app.scripts.alerts dispatch       push what is due now (as the worker does
                                                every minute)

Exit code 0: done; 1: the alert cannot be approved or cancelled (the message says why);
2: `dispatch` while Web Push is off (no usable VAPID keys).
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TextIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.logging import configure_logging
from app.models import Alert, Area, RiskScore
from app.services.alerts.dispatcher import dispatch
from app.services.alerts.policy import IN_FORCE
from app.services.alerts.review import ReviewError, approve_alert, cancel_alert
from app.services.alerts.settings import delivery_settings
from app.services.alerts.templates_th import get_templates, local_time
from app.services.alerts.webpush import build_sender
from app.services.risk_engine.config import get_config

EXIT_REFUSED = 1
EXIT_PUSH_OFF = 2
LIST_ALL_LIMIT = 50
_MESSAGE_PREVIEW = 60


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.scripts.alerts")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="alerts waiting for review and in force")
    listing.add_argument(
        "--all", action="store_true", help=f"the latest {LIST_ALL_LIMIT} of every status"
    )
    approve = commands.add_parser("approve", help="approve an alert waiting for review")
    approve.add_argument("alert_id", type=int)
    cancel = commands.add_parser("cancel", help="cancel an alert waiting or in force")
    cancel.add_argument("alert_id", type=int)
    commands.add_parser("dispatch", help="push what is due now")
    return parser.parse_args(argv)


def _list(session: Session, show_all: bool, out: TextIO) -> int:
    query = (
        select(Alert, Area.name_th, RiskScore)
        .join(Area, Area.id == Alert.area_id)
        .join(RiskScore, RiskScore.id == Alert.risk_score_id)
        .order_by(Alert.id.desc())
    )
    query = query.limit(LIST_ALL_LIMIT) if show_all else query.where(Alert.status.in_(IN_FORCE))
    rows = session.execute(query).all()
    if not rows:
        print("no alerts" if show_all else "no alerts waiting for review or in force", file=out)
    for alert, name, score in rows:
        message = alert.message_th.replace("\n", " ")
        if len(message) > _MESSAGE_PREVIEW:
            message = message[:_MESSAGE_PREVIEW] + "..."
        print(
            f"#{alert.id}  {alert.tier:<6}  {alert.status:<14}  area {alert.area_id} {name}  "
            f"score {score.score}{' (simulated)' if score.is_simulated else ''}  "
            f"created {local_time(alert.created_at)} Bangkok  {message}",
            file=out,
        )
    return 0


def _dispatch(session: Session, out: TextIO) -> int:
    settings = get_settings()
    sender = build_sender(settings)
    report = dispatch(
        session,
        sender,
        now=datetime.now(UTC),
        settings=delivery_settings(settings, get_config()),
        templates=get_templates(),
    )
    if sender is None:
        print(
            f"Web Push is off (VAPID keys not set or unusable): {report.not_configured} "
            "alert(s) in force not pushed. See python -m app.scripts.generate_vapid",
            file=out,
        )
        return EXIT_PUSH_OFF
    print(
        f"{report.alerts} alert(s) in force: {report.sent} pushed, {report.failed} failed, "
        f"{report.gone} subscription(s) gone",
        file=out,
    )
    return 0


def run(
    args: argparse.Namespace, session: Session, *, now: datetime, out: TextIO, err: TextIO
) -> int:
    if args.command == "list":
        return _list(session, args.all, out)
    if args.command == "dispatch":
        return _dispatch(session, out)
    try:
        if args.command == "approve":
            alert = approve_alert(session, args.alert_id, now=now)
            session.commit()
            print(
                f"alert {alert.id} approved and sent at {local_time(now)} Bangkok; the worker "
                "pushes it within a minute (or run: python -m app.scripts.alerts dispatch)",
                file=out,
            )
        else:
            alert = cancel_alert(session, args.alert_id)
            session.commit()
            print(f"alert {alert.id} cancelled", file=out)
    except ReviewError as error:
        session.rollback()
        print(f"error: {error}", file=err)
        return EXIT_REFUSED
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(get_settings().log_level)
    with get_sessionmaker()() as session:
        return run(args, session, now=datetime.now(UTC), out=sys.stdout, err=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
