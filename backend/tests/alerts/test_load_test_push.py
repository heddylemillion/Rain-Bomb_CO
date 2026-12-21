import ipaddress
import json
from pathlib import Path

import pytest
from alert_builders import add_alert, add_score, add_subscription
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, PushSubscription, RiskScore
from scripts.load_test_push import (
    AllowedDatabase,
    DatabaseIdentity,
    cleanup_load_test_run,
    load_target_allowlist,
    validate_database_identity,
)


def test_target_config_parses_separate_environment_allowlists(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.json"
    config_path.write_text(
        json.dumps(
            {
                "test": [
                    {"address": "192.0.2.0/24", "port": 5432, "database": "rainburst_test"}
                ],
                "staging": [],
                "production": [],
            }
        ),
        encoding="utf-8",
    )

    targets = load_target_allowlist(config_path)

    assert targets["test"] == (
        AllowedDatabase(ipaddress.ip_network("192.0.2.0/24"), 5432, "rainburst_test"),
    )
    assert targets["staging"] == ()
    assert targets["production"] == ()


def test_target_config_rejects_an_allowlist_that_trusts_every_address(tmp_path: Path) -> None:
    config_path = tmp_path / "targets.json"
    config_path.write_text(
        json.dumps(
            {
                "test": [{"address": "0.0.0.0/0", "port": 5432, "database": "rainburst_test"}],
                "staging": [],
                "production": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="every IP"):
        load_target_allowlist(config_path)


def test_load_test_requires_environment_marker_and_exact_database_identity() -> None:
    targets = {
        "test": (AllowedDatabase(ipaddress.ip_network("192.0.2.10/32"), 5432, "rainburst_test"),),
        "staging": (),
        "production": (),
    }
    identity = DatabaseIdentity(
        ipaddress.ip_address("192.0.2.10"), 5432, "rainburst_test", "test"
    )

    validate_database_identity("test", identity, targets)

    with pytest.raises(RuntimeError, match="Production"):
        validate_database_identity("production", identity, targets)
    with pytest.raises(RuntimeError, match="marker"):
        validate_database_identity(
            "test",
            DatabaseIdentity(identity.address, 5432, "rainburst_test", "staging"),
            targets,
        )
    with pytest.raises(RuntimeError, match="allowlist"):
        validate_database_identity(
            "test",
            DatabaseIdentity(identity.address, 5433, "rainburst_test", "test"),
            targets,
        )


def test_load_test_cleanup_deletes_only_rows_with_its_run_id(seeded: Session) -> None:
    run_id = "a" * 32
    kept_score = add_score(seeded, 990101)
    kept_alert = add_alert(seeded, kept_score)
    kept_subscription = add_subscription(seeded, "keep", [990101])
    run_score = add_score(
        seeded, 990101, components={"load_test": True, "load_test_run_id": run_id}
    )
    run_alert = add_alert(seeded, run_score)
    run_subscription = add_subscription(seeded, f"loadtest-{run_id}-1", [990101])
    kept_alert_id, kept_score_id, kept_subscription_id = (
        kept_alert.id,
        kept_score.id,
        kept_subscription.id,
    )
    run_alert_id, run_score_id, run_subscription_id = (
        run_alert.id,
        run_score.id,
        run_subscription.id,
    )

    cleanup_load_test_run(seeded, run_id)
    seeded.commit()

    assert seeded.scalar(select(Alert).where(Alert.id == kept_alert_id)) is not None
    assert seeded.scalar(select(RiskScore).where(RiskScore.id == kept_score_id)) is not None
    assert (
        seeded.scalar(select(PushSubscription).where(PushSubscription.id == kept_subscription_id))
        is not None
    )
    assert seeded.scalar(select(Alert).where(Alert.id == run_alert_id)) is None
    assert seeded.scalar(select(RiskScore).where(RiskScore.id == run_score_id)) is None
    assert (
        seeded.scalar(select(PushSubscription).where(PushSubscription.id == run_subscription_id))
        is None
    )
