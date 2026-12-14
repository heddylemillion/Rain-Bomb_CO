"""add_pending_review_status

Revision ID: 1c9721e43f5f
Revises: 0003
Create Date: 2026-12-14 06:00:43.697263

"""

from collections.abc import Sequence

revision: str = "1c9721e43f5f"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
