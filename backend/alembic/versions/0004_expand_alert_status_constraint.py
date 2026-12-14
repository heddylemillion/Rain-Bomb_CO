"""Expand allowed alert statuses for current code and legacy rows.

Revision ID: 0004
Revises: 1c9721e43f5f
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "1c9721e43f5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_alert_status_valid"), "alert", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_status_valid"),
        "alert",
        "status IN ('pending', 'acknowledged', 'expired', "
        "'pending_review', 'sent', 'cancelled')",
    )


def downgrade() -> None:
    op.execute("UPDATE alert SET status = 'pending' WHERE status = 'pending_review'")
    op.drop_constraint(op.f("ck_alert_status_valid"), "alert", type_="check")
    op.create_check_constraint(
        op.f("ck_alert_status_valid"),
        "alert",
        "status IN ('pending', 'acknowledged', 'expired')",
    )
