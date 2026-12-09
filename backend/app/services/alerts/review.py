"""A person's decisions on alerts: approve one waiting for review, or cancel one in force.

Used by `python -m app.scripts.alerts` until the admin dashboard (Phase 8) calls the same
functions. The caller commits.
"""

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Alert
from app.services.alerts.policy import IN_FORCE


class ReviewError(ValueError):
    """The alert cannot be approved or cancelled as things are. The message says why."""


def _locked(session: Session, alert_id: int) -> Alert:
    alert = session.get(Alert, alert_id, with_for_update=True)
    if alert is None:
        raise ReviewError(f"alert {alert_id} not found")
    return alert


def approve_alert(
    session: Session, alert_id: int, *, now: datetime, approved_by: int | None = None
) -> Alert:
    """pending_review -> sent. The dispatcher pushes it on its next run (within a minute).

    `approved_by` is the admin user; None for an approval from the command line.
    """
    alert = _locked(session, alert_id)
    if alert.status != "pending_review":
        raise ReviewError(
            f"alert {alert_id} is {alert.status}; only pending_review alerts can be approved"
        )
    alert.status = "sent"
    alert.sent_at = now
    alert.approved_by = approved_by
    session.flush()
    return alert


def cancel_alert(session: Session, alert_id: int) -> Alert:
    """pending_review or sent -> cancelled: no more pushes, and it leaves /alerts/active."""
    alert = _locked(session, alert_id)
    if alert.status not in IN_FORCE:
        raise ReviewError(
            f"alert {alert_id} is {alert.status}; only alerts in force can be cancelled"
        )
    alert.status = "cancelled"
    session.flush()
    return alert
