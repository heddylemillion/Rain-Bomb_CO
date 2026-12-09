"""observation: one row per reading

Adds a unique index so that fetching an overlapping time range again stores nothing twice.
valid_for is NULL for observed values, hence NULLS NOT DISTINCT (PostgreSQL 15+).
Existing duplicate readings are removed first (the oldest row of each is kept).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A worker that ran before this migration may have stored a reading more than once:
    # keep the oldest row of each reading so that the unique index can be built.
    op.execute(
        """
        DELETE FROM observation AS newer
        USING observation AS older
        WHERE newer.id > older.id
          AND newer.area_id = older.area_id
          AND newer.source = older.source
          AND newer.variable = older.variable
          AND newer.observed_at = older.observed_at
          AND newer.valid_for IS NOT DISTINCT FROM older.valid_for
        """
    )
    op.create_index(
        "uq_observation_reading",
        "observation",
        ["area_id", "source", "variable", "observed_at", "valid_for"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_index("uq_observation_reading", table_name="observation")
