"""alert_delivery: pushes of an alert to each subscription

One row per (alert, subscription) that the dispatcher has tried: how many pushes, when the
latest was tried and how it went. Used to retry failures and to resend urgent alerts that
were not acknowledged (docs/adr/007-alerts-and-push.md).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "alert_delivery",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("alert_id", sa.BigInteger(), nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_status", sa.Text(), nullable=False),
        sa.CheckConstraint("attempts >= 1", name=op.f("ck_alert_delivery_attempts_positive")),
        sa.CheckConstraint(
            "last_status IN ('sent', 'failed', 'gone')",
            name=op.f("ck_alert_delivery_last_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alert.id"],
            name=op.f("fk_alert_delivery_alert_id_alert"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["push_subscription.id"],
            name=op.f("fk_alert_delivery_subscription_id_push_subscription"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_delivery")),
        sa.UniqueConstraint(
            "alert_id",
            "subscription_id",
            name=op.f("uq_alert_delivery_alert_id_subscription_id"),
        ),
    )
    op.create_index(
        "ix_alert_delivery_subscription_id", "alert_delivery", ["subscription_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_alert_delivery_subscription_id", table_name="alert_delivery")
    op.drop_table("alert_delivery")
