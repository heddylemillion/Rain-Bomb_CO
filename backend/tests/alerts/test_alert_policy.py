"""Alert policy (CLAUDE.md section 7), written before the code: cooldown, hysteresis,
approval, data-quality review and resend. Pure functions: no database, no clock."""

from datetime import UTC, datetime, timedelta

import pytest

from app.services.alerts.policy import (
    AlertFacts,
    PolicySettings,
    ScoreFacts,
    decide,
    delivery_due,
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def settings(**overrides: object) -> PolicySettings:
    values: dict[str, object] = {
        "medium_min": 40,
        "high_min": 70,
        "cooldown": timedelta(minutes=60),
        "hysteresis_points": 5,
        "urgent_requires_approval": True,
        "ack_resend": timedelta(minutes=10),
        "max_resends": 3,
    }
    values.update(overrides)
    return PolicySettings(**values)  # type: ignore[arg-type]


def score(
    value: int,
    tier: str,
    *,
    stale: tuple[str, ...] = (),
    missing: tuple[str, ...] = (),
    simulated: bool = False,
) -> ScoreFacts:
    return ScoreFacts(
        score=value,
        tier=tier,  # type: ignore[arg-type]
        is_simulated=simulated,
        stale_inputs=stale,
        missing_inputs=missing,
    )


def alert(alert_id: int, tier: str, status: str, minutes_ago: float = 120) -> AlertFacts:
    return AlertFacts(
        id=alert_id,
        tier=tier,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        created_at=NOW - timedelta(minutes=minutes_ago),
    )


# --- raising an alert ------------------------------------------------------------------------


def test_a_low_score_with_no_alerts_does_nothing() -> None:
    decision = decide(score(39, "low"), [], now=NOW, settings=settings())
    assert decision.tier == "low"
    assert decision.raise_alert is None
    assert decision.expire_ids == ()


def test_a_medium_score_raises_a_medium_alert_that_is_sent_directly() -> None:
    decision = decide(score(40, "medium"), [], now=NOW, settings=settings())
    assert decision.tier == "medium"
    assert decision.raise_alert is not None
    assert decision.raise_alert.tier == "medium"
    assert decision.raise_alert.status == "sent"
    assert decision.raise_alert.review_reasons == ()


def test_a_high_score_raises_a_high_alert_waiting_for_approval() -> None:
    decision = decide(score(70, "high"), [], now=NOW, settings=settings())
    assert decision.raise_alert is not None
    assert decision.raise_alert.tier == "high"
    assert decision.raise_alert.status == "pending_review"
    assert decision.raise_alert.review_reasons == ("approval_required",)


def test_without_required_approval_a_high_alert_is_sent_directly() -> None:
    decision = decide(
        score(85, "high"), [], now=NOW, settings=settings(urgent_requires_approval=False)
    )
    assert decision.raise_alert is not None
    assert decision.raise_alert.status == "sent"


def test_a_simulated_score_goes_through_the_same_rules() -> None:
    # Drills exercise the real path; the simulated label is added to the messages.
    real = decide(score(70, "high"), [], now=NOW, settings=settings())
    drill = decide(score(70, "high", simulated=True), [], now=NOW, settings=settings())
    assert drill == real


# --- data quality: medium alerts on doubtful data wait for review (ASSUMPTION) ---------------


def test_a_medium_alert_on_a_score_with_stale_inputs_waits_for_review() -> None:
    decision = decide(
        score(50, "medium", stale=("canal_level_m",)), [], now=NOW, settings=settings()
    )
    assert decision.raise_alert is not None
    assert decision.raise_alert.status == "pending_review"
    assert decision.raise_alert.review_reasons == ("stale_inputs",)


@pytest.mark.parametrize(
    ("missing", "status"),
    [
        ((), "sent"),
        (("tide_max_next6h_m", "tide_pctile"), "sent"),  # e.g. an area without a tide station
        (("tide_max_next6h_m", "tide_pctile", "canal_level_m"), "pending_review"),
        (
            (
                "rain_mm",
                "rain_intensity_mm_hr",
                "tide_max_next6h_m",
                "tide_pctile",
                "canal_level_m",
            ),
            "pending_review",
        ),  # every feed down: the fallbacks alone make "medium"
    ],
)
def test_a_medium_alert_with_three_or_more_missing_inputs_waits_for_review(
    missing: tuple[str, ...], status: str
) -> None:
    decision = decide(score(50, "medium", missing=missing), [], now=NOW, settings=settings())
    assert decision.raise_alert is not None
    assert decision.raise_alert.status == status
    if status == "pending_review":
        assert decision.raise_alert.review_reasons == ("missing_inputs",)


def test_every_reason_for_review_is_listed() -> None:
    doubtful = score(
        55, "medium", stale=("rain_mm",), missing=("rain_mm", "tide_pctile", "canal_level_m")
    )
    decision = decide(doubtful, [], now=NOW, settings=settings())
    assert decision.raise_alert is not None
    assert decision.raise_alert.review_reasons == ("stale_inputs", "missing_inputs")


def test_high_alerts_follow_only_the_approval_setting() -> None:
    # The data-quality review is for medium alerts (the lead's decision); an urgent alert
    # is held back only when URGENT_REQUIRES_APPROVAL says so.
    doubtful = score(90, "high", stale=("rain_mm",))
    decision = decide(doubtful, [], now=NOW, settings=settings(urgent_requires_approval=False))
    assert decision.raise_alert is not None
    assert decision.raise_alert.status == "sent"


# --- no duplicates, upgrades -------------------------------------------------------------------


@pytest.mark.parametrize("status", ["sent", "pending_review"])
def test_an_alert_of_the_same_tier_in_force_is_not_raised_again(status: str) -> None:
    decision = decide(score(80, "high"), [alert(7, "high", status)], now=NOW, settings=settings())
    assert decision.tier == "high"
    assert decision.raise_alert is None
    assert decision.expire_ids == ()


def test_an_upgrade_from_medium_to_high_is_immediate_and_keeps_the_medium_alert() -> None:
    in_force = [alert(1, "medium", "sent", minutes_ago=5)]  # medium raised 5 minutes ago
    decision = decide(score(71, "high"), in_force, now=NOW, settings=settings())
    assert decision.tier == "high"
    assert decision.raise_alert is not None
    assert decision.raise_alert.tier == "high"
    assert decision.expire_ids == ()  # the medium alert stays in force under the high one


def test_alerts_that_are_no_longer_in_force_do_not_set_the_current_tier() -> None:
    old = [alert(1, "high", "expired"), alert(2, "high", "cancelled")]
    decision = decide(score(45, "medium"), old, now=NOW, settings=settings())
    assert decision.tier == "medium"
    assert decision.raise_alert is not None
    assert decision.raise_alert.tier == "medium"
    assert decision.expire_ids == ()


# --- cooldown per area per tier ----------------------------------------------------------------


@pytest.mark.parametrize("status", ["cancelled", "expired"])
def test_the_same_tier_is_not_raised_again_within_the_cooldown(status: str) -> None:
    recent = [alert(3, "high", status, minutes_ago=30)]
    decision = decide(score(80, "high"), recent, now=NOW, settings=settings())
    assert decision.raise_alert is None
    assert decision.suppressed_by_cooldown == "high"


@pytest.mark.parametrize(("minutes_ago", "raised"), [(59, False), (59.99, False), (60, True)])
def test_the_cooldown_ends_exactly_after_alert_cooldown_minutes(
    minutes_ago: float, raised: bool
) -> None:
    recent = [alert(3, "high", "cancelled", minutes_ago=minutes_ago)]
    decision = decide(score(80, "high"), recent, now=NOW, settings=settings())
    assert (decision.raise_alert is not None) is raised
    assert decision.suppressed_by_cooldown == (None if raised else "high")


def test_the_cooldown_is_per_tier() -> None:
    recent_high = [alert(3, "high", "expired", minutes_ago=10)]
    medium = decide(score(50, "medium"), recent_high, now=NOW, settings=settings())
    assert medium.raise_alert is not None
    assert medium.raise_alert.tier == "medium"

    recent_medium = [alert(4, "medium", "expired", minutes_ago=10)]
    high = decide(score(90, "high"), recent_medium, now=NOW, settings=settings())
    assert high.raise_alert is not None
    assert high.raise_alert.tier == "high"


def test_a_cooldown_of_zero_never_holds_an_alert_back() -> None:
    recent = [alert(3, "high", "cancelled", minutes_ago=0)]
    decision = decide(score(80, "high"), recent, now=NOW, settings=settings(cooldown=timedelta(0)))
    assert decision.raise_alert is not None


# --- hysteresis: a tier drops only once the score is ALERT_HYSTERESIS_POINTS below -------------


@pytest.mark.parametrize("value", [69, 68, 67, 66])
def test_a_high_tier_is_held_until_the_score_is_five_points_below_its_threshold(
    value: int,
) -> None:
    decision = decide(
        score(value, "medium"), [alert(1, "high", "sent")], now=NOW, settings=settings()
    )
    assert decision.tier == "high"
    assert decision.held_by_hysteresis is True
    assert decision.expire_ids == ()
    assert decision.raise_alert is None  # no medium alert while high is held


def test_at_five_points_below_the_high_alert_expires_and_a_medium_one_is_raised() -> None:
    decision = decide(score(65, "medium"), [alert(1, "high", "sent")], now=NOW, settings=settings())
    assert decision.tier == "medium"
    assert decision.held_by_hysteresis is False
    assert decision.expire_ids == (1,)
    assert decision.raise_alert is not None
    assert decision.raise_alert.tier == "medium"


def test_a_drop_to_medium_with_a_medium_alert_in_force_only_expires_the_high_one() -> None:
    in_force = [alert(1, "medium", "sent"), alert(2, "high", "sent")]
    decision = decide(score(60, "medium"), in_force, now=NOW, settings=settings())
    assert decision.expire_ids == (2,)
    assert decision.raise_alert is None


@pytest.mark.parametrize(("value", "expired"), [(39, ()), (36, ()), (35, (1,)), (0, (1,))])
def test_a_medium_tier_drops_to_low_at_five_points_below_its_threshold(
    value: int, expired: tuple[int, ...]
) -> None:
    decision = decide(
        score(value, "low"), [alert(1, "medium", "sent")], now=NOW, settings=settings()
    )
    assert decision.expire_ids == expired
    assert decision.tier == ("low" if expired else "medium")
    assert decision.raise_alert is None


def test_a_large_drop_expires_every_alert_in_force() -> None:
    in_force = [alert(1, "medium", "sent"), alert(2, "high", "pending_review")]
    decision = decide(score(20, "low"), in_force, now=NOW, settings=settings())
    assert decision.tier == "low"
    assert sorted(decision.expire_ids) == [1, 2]


def test_a_drop_held_at_medium_never_raises_an_alert_above_the_score_tier() -> None:
    # 37 is low, but still within 5 points of medium: the area is held at medium. The high
    # alert expires; no new medium alert is raised on a score the engine called low.
    decision = decide(score(37, "low"), [alert(1, "high", "sent")], now=NOW, settings=settings())
    assert decision.tier == "medium"
    assert decision.expire_ids == (1,)
    assert decision.raise_alert is None


def test_a_pending_high_alert_also_expires_when_the_tier_drops() -> None:
    pending = [alert(1, "high", "pending_review")]
    decision = decide(score(50, "medium"), pending, now=NOW, settings=settings())
    assert decision.expire_ids == (1,)


def test_hysteresis_uses_the_configured_thresholds() -> None:
    custom = settings(medium_min=50, high_min=80, hysteresis_points=10)
    held = decide(score(71, "medium"), [alert(1, "high", "sent")], now=NOW, settings=custom)
    assert held.tier == "high"
    dropped = decide(score(70, "medium"), [alert(1, "high", "sent")], now=NOW, settings=custom)
    assert dropped.expire_ids == (1,)


def test_without_hysteresis_a_tier_drops_as_soon_as_the_score_does() -> None:
    no_hysteresis = settings(hysteresis_points=0)
    decision = decide(
        score(69, "medium"), [alert(1, "high", "sent")], now=NOW, settings=no_hysteresis
    )
    assert decision.expire_ids == (1,)


# --- settings -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"medium_min": 70, "high_min": 70},
        {"hysteresis_points": -1},
        {"cooldown": timedelta(minutes=-1)},
        {"ack_resend": timedelta(0)},
        {"max_resends": -1},
    ],
)
def test_impossible_settings_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        settings(**overrides)


# --- resend: urgent alerts go out again until acknowledged --------------------------------------


def due(
    *,
    tier: str = "high",
    attempts: int = 1,
    last_status: str | None = "sent",
    minutes_since: float = 0,
    acked: bool = False,
    **overrides: object,
) -> bool:
    return delivery_due(
        tier=tier,  # type: ignore[arg-type]
        attempts=attempts,
        last_status=last_status,  # type: ignore[arg-type]
        last_sent_at=None if attempts == 0 else NOW - timedelta(minutes=minutes_since),
        acked=acked,
        now=NOW,
        settings=settings(**overrides),
    )


@pytest.mark.parametrize("tier", ["medium", "high"])
def test_a_subscription_never_tried_is_due(tier: str) -> None:
    assert due(tier=tier, attempts=0, last_status=None) is True


@pytest.mark.parametrize(("minutes_since", "expected"), [(9, False), (9.99, False), (10, True)])
def test_an_unacknowledged_urgent_alert_is_resent_after_ack_resend_minutes(
    minutes_since: float, expected: bool
) -> None:
    assert due(minutes_since=minutes_since) is expected


@pytest.mark.parametrize(("attempts", "expected"), [(1, True), (2, True), (3, True), (4, False)])
def test_an_urgent_alert_is_resent_at_most_max_resends_times(attempts: int, expected: bool) -> None:
    assert due(attempts=attempts, minutes_since=30) is expected


def test_with_max_resends_zero_an_urgent_alert_is_sent_once() -> None:
    assert due(attempts=1, minutes_since=30, max_resends=0) is False


def test_a_medium_alert_is_never_resent() -> None:
    assert due(tier="medium", minutes_since=600) is False


@pytest.mark.parametrize("attempts", [0, 1, 2])
def test_an_acknowledged_alert_is_never_sent_again(attempts: int) -> None:
    status = None if attempts == 0 else "sent"
    assert due(attempts=attempts, last_status=status, minutes_since=30, acked=True) is False


@pytest.mark.parametrize("tier", ["medium", "high"])
def test_a_failed_attempt_is_retried_on_the_next_run(tier: str) -> None:
    assert due(tier=tier, last_status="failed", minutes_since=0) is True


def test_failed_attempts_count_against_the_same_limit() -> None:
    assert due(attempts=4, last_status="failed") is False


def test_a_subscription_that_is_gone_is_never_tried_again() -> None:
    assert due(last_status="gone", minutes_since=600) is False
