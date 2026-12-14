"""Reviewing alerts before the admin dashboard exists (Phase 8):
`python -m app.scripts.alerts list | approve ID | cancel ID | dispatch`."""

from datetime import UTC, datetime, timedelta

import pytest
from alert_builders import (
    NOW,
    FakeSender,
    add_alert,
    add_score,
    add_subscription,
    delivery_settings,
)
from sqlalchemy.orm import Session

from app.models import Alert
from app.scripts import alerts as cli
from app.services.alerts.dispatcher import dispatch
from app.services.alerts.review import ReviewError, approve_alert, cancel_alert
from app.services.alerts.templates_th import get_templates


class Borrowed:
    """Lends the test's session to code that opens its own."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def __enter__(self) -> Session:
        return self.session

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture
def borrowed(seeded: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setattr(cli, "get_sessionmaker", lambda: lambda: Borrowed(seeded))
    return seeded


# --- approve and cancel -----------------------------------------------------------------------


def test_approving_a_pending_alert_sends_it(seeded: Session) -> None:
    alert = add_alert(seeded, add_score(seeded, 990101), status="pending_review")
    later = datetime(2026, 12, 9, 10, 20, tzinfo=UTC)
    approved = approve_alert(seeded, alert.id, now=later)
    seeded.commit()
    assert (approved.status, approved.sent_at, approved.approved_by) == ("sent", later, None)


def test_approved_alert_is_dispatched_and_keeps_sent_at(seeded: Session) -> None:
    add_subscription(seeded, "one", [990101])
    alert = add_alert(seeded, add_score(seeded, 990101), status="pending_review")
    approved_at = NOW + timedelta(minutes=5)
    approve_alert(seeded, alert.id, now=approved_at)
    seeded.commit()

    sender = FakeSender()
    report = dispatch(
        seeded,
        sender,
        now=approved_at + timedelta(seconds=1),
        settings=delivery_settings(),
        templates=get_templates(),
    )

    seeded.refresh(alert)
    assert (alert.status, alert.sent_at) == ("sent", approved_at)
    assert report.sent == 1
    assert len(sender.calls) == 1


@pytest.mark.parametrize("status", ["sent", "cancelled", "expired"])
def test_only_a_pending_alert_can_be_approved(seeded: Session, status: str) -> None:
    alert = add_alert(seeded, add_score(seeded, 990101), status=status)
    with pytest.raises(ReviewError, match=status):
        approve_alert(seeded, alert.id, now=NOW)


@pytest.mark.parametrize("status", ["pending_review", "sent"])
def test_an_alert_in_force_can_be_cancelled(seeded: Session, status: str) -> None:
    alert = add_alert(seeded, add_score(seeded, 990101), status=status)
    assert cancel_alert(seeded, alert.id).status == "cancelled"


@pytest.mark.parametrize("status", ["cancelled", "expired"])
def test_an_alert_no_longer_in_force_cannot_be_cancelled(seeded: Session, status: str) -> None:
    alert = add_alert(seeded, add_score(seeded, 990101), status=status)
    with pytest.raises(ReviewError, match=status):
        cancel_alert(seeded, alert.id)


def test_an_unknown_alert_is_reported(seeded: Session) -> None:
    with pytest.raises(ReviewError, match="not found"):
        approve_alert(seeded, 123456789, now=NOW)
    with pytest.raises(ReviewError, match="not found"):
        cancel_alert(seeded, 123456789)


# --- the command line ---------------------------------------------------------------------------


def test_list_shows_the_alerts_waiting_and_in_force(
    borrowed: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    pending = add_alert(borrowed, add_score(borrowed, 990101, score=87), status="pending_review")
    sent = add_alert(borrowed, add_score(borrowed, 990102, score=50, tier="medium"))
    expired = add_alert(borrowed, add_score(borrowed, 990102), status="expired")
    assert cli.main(["list"]) == 0
    out = capsys.readouterr().out
    assert f"#{pending.id}" in out and "pending_review" in out and "87" in out
    assert f"#{sent.id}" in out
    assert "simulated" in out
    assert f"#{expired.id}" not in out
    assert cli.main(["list", "--all"]) == 0
    assert f"#{expired.id}" in capsys.readouterr().out


def test_approve_and_cancel_from_the_command_line(
    borrowed: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    one = add_alert(borrowed, add_score(borrowed, 990101), status="pending_review")
    two = add_alert(borrowed, add_score(borrowed, 990102), status="pending_review")
    assert cli.main(["approve", str(one.id)]) == 0
    assert cli.main(["cancel", str(two.id)]) == 0
    borrowed.expire_all()
    assert borrowed.get(Alert, one.id).status == "sent"  # type: ignore[union-attr]
    assert borrowed.get(Alert, two.id).status == "cancelled"  # type: ignore[union-attr]
    assert "approved" in capsys.readouterr().out


def test_a_refused_review_exits_with_1(
    borrowed: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    alert = add_alert(borrowed, add_score(borrowed, 990101), status="expired")
    assert cli.main(["approve", str(alert.id)]) == 1
    assert "expired" in capsys.readouterr().err


def test_dispatch_pushes_now(
    borrowed: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    add_subscription(borrowed, "one", [990101])
    add_alert(borrowed, add_score(borrowed, 990101))
    sender = FakeSender()
    monkeypatch.setattr(cli, "build_sender", lambda _settings: sender)
    assert cli.main(["dispatch"]) == 0
    assert len(sender.calls) == 1
    assert "1 pushed" in capsys.readouterr().out


def test_dispatch_without_vapid_keys_exits_with_2(
    borrowed: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "build_sender", lambda _settings: None)
    assert cli.main(["dispatch"]) == 2
