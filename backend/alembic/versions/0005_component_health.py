"""add shared component health state

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "component_health",
        sa.Column("component", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "component IN ('scheduler', 'llm', 'push')",
            name=op.f("ck_component_health_component_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'degraded', 'down')",
            name=op.f("ck_component_health_status_valid"),
        ),
        sa.CheckConstraint(
            "detail IN ('healthy', 'failed', 'provider_error', 'dispatch_error', "
            "'not_configured')",
            name=op.f("ck_component_health_detail_valid"),
        ),
        sa.PrimaryKeyConstraint("component", name=op.f("pk_component_health")),
    )


def downgrade() -> None:
    op.drop_table("component_health")
