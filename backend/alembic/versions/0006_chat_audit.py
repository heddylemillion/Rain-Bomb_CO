"""add metadata-only chatbot audit records

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('emergency', 'normal')",
            name=op.f("ck_chat_audit_category_valid"),
        ),
        sa.CheckConstraint(
            "length(request_id) > 0",
            name=op.f("ck_chat_audit_request_id_nonempty"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_audit")),
    )
    op.create_index("ix_chat_audit_request_id", "chat_audit", ["request_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_audit_request_id", table_name="chat_audit")
    op.drop_table("chat_audit")
