"""initial schema

The ten tables of the data model (CLAUDE.md section 5), without the sensor tables.

Revision ID: 0001
Revises:
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The dev image already has both extensions; any other database gets them here.
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "admin_user",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_admin_user_email_lower_case")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_user")),
        sa.UniqueConstraint("email", name=op.f("uq_admin_user_email")),
    )

    op.create_geospatial_table(
        "area",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("name_th", sa.Text(), nullable=False),
        sa.Column("district_th", sa.Text(), nullable=False),
        sa.Column("province_th", sa.Text(), nullable=False),
        sa.Column(
            "geom",
            Geometry(
                geometry_type="MULTIPOLYGON",
                srid=4326,
                dimension=2,
                spatial_index=False,
                from_text="ST_GeomFromEWKT",
                name="geometry",
                nullable=False,
            ),
            nullable=False,
        ),
        sa.Column("cn", sa.Double(), nullable=False),
        sa.Column("soil_group", sa.Text(), nullable=False),
        sa.Column("elevation_pctile", sa.Double(), nullable=False),
        sa.Column("drain_capacity_mm_hr", sa.Double(), nullable=False),
        sa.Column("bank_height_m", sa.Double(), nullable=False),
        sa.Column("exposure", sa.Double(), nullable=False),
        sa.Column("tide_station_id", sa.Text(), nullable=True),
        sa.Column("canal_station_id", sa.Text(), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "soil_group IN ('A', 'B', 'C', 'D')", name=op.f("ck_area_soil_group_valid")
        ),
        sa.CheckConstraint("bank_height_m > 0", name=op.f("ck_area_bank_height_positive")),
        sa.CheckConstraint("cn > 0 AND cn <= 100", name=op.f("ck_area_cn_range")),
        sa.CheckConstraint(
            "drain_capacity_mm_hr > 0", name=op.f("ck_area_drain_capacity_positive")
        ),
        sa.CheckConstraint(
            "elevation_pctile BETWEEN 0 AND 1", name=op.f("ck_area_elevation_pctile_range")
        ),
        sa.CheckConstraint("exposure BETWEEN 0 AND 1", name=op.f("ck_area_exposure_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_area")),
    )
    op.create_geospatial_index(
        "idx_area_geom",
        "area",
        ["geom"],
        unique=False,
        postgresql_using="gist",
        postgresql_ops={},
    )

    op.create_table(
        "chat_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column(
            "tools_called",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("data_version", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_log")),
    )
    op.create_index("ix_chat_log_session_id", "chat_log", ["session_id"], unique=False)

    op.create_table(
        "push_subscription",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column("area_ids", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_push_subscription")),
        sa.UniqueConstraint("endpoint", name=op.f("uq_push_subscription_endpoint")),
    )
    op.create_index(
        "ix_push_subscription_area_ids",
        "push_subscription",
        ["area_ids"],
        unique=False,
        postgresql_using="gin",
    )

    op.create_table(
        "rag_document",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("chunk", sa.Text(), nullable=False),
        sa.Column("embedding", VECTOR(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rag_document")),
    )

    op.create_table(
        "observation",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("variable", sa.Text(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_forecast", sa.Boolean(), nullable=False),
        sa.Column("valid_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["area_id"], ["area.id"], name=op.f("fk_observation_area_id_area")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observation")),
    )
    op.create_index(
        "ix_observation_area_variable_time",
        "observation",
        ["area_id", "variable", "observed_at"],
        unique=False,
    )

    op.create_table(
        "risk_score",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("components", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("compound_flag", sa.Boolean(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("data_version", sa.Text(), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "tier IN ('low', 'medium', 'high')", name=op.f("ck_risk_score_tier_valid")
        ),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_risk_score_score_range")),
        sa.ForeignKeyConstraint(["area_id"], ["area.id"], name=op.f("fk_risk_score_area_id_area")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_score")),
    )
    op.create_index(
        "ix_risk_score_area_computed_at", "risk_score", ["area_id", "computed_at"], unique=False
    )

    op.create_table(
        "alert",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("risk_score_id", sa.BigInteger(), nullable=False),
        sa.Column("tier", sa.Text(), nullable=False),
        sa.Column("message_th", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending_review', 'sent', 'cancelled', 'expired')",
            name=op.f("ck_alert_status_valid"),
        ),
        sa.CheckConstraint("tier IN ('medium', 'high')", name=op.f("ck_alert_tier_valid")),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["admin_user.id"],
            name=op.f("fk_alert_approved_by_admin_user"),
        ),
        sa.ForeignKeyConstraint(["area_id"], ["area.id"], name=op.f("fk_alert_area_id_area")),
        sa.ForeignKeyConstraint(
            ["risk_score_id"], ["risk_score.id"], name=op.f("fk_alert_risk_score_id_risk_score")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert")),
    )
    op.create_index("ix_alert_area_created_at", "alert", ["area_id", "created_at"], unique=False)

    op.create_table(
        "alert_ack",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("alert_id", sa.BigInteger(), nullable=False),
        sa.Column("subscription_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "acked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alert.id"],
            name=op.f("fk_alert_ack_alert_id_alert"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"],
            ["push_subscription.id"],
            name=op.f("fk_alert_ack_subscription_id_push_subscription"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_ack")),
        sa.UniqueConstraint(
            "alert_id", "subscription_id", name=op.f("uq_alert_ack_alert_id_subscription_id")
        ),
    )
    op.create_index("ix_alert_ack_subscription_id", "alert_ack", ["subscription_id"], unique=False)

    op.create_table(
        "community_report",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("alert_id", sa.BigInteger(), nullable=True),
        sa.Column("flooded", sa.Boolean(), nullable=False),
        sa.Column("depth_cm", sa.SmallInteger(), nullable=True),
        sa.Column("photo_url", sa.Text(), nullable=True),
        sa.Column("lat", sa.Numeric(precision=6, scale=3), nullable=True),
        sa.Column("lon", sa.Numeric(precision=7, scale=3), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("verified", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint(
            "(lat IS NULL) = (lon IS NULL)", name=op.f("ck_community_report_lat_lon_together")
        ),
        sa.CheckConstraint("depth_cm >= 0", name=op.f("ck_community_report_depth_not_negative")),
        sa.CheckConstraint("lat BETWEEN -90 AND 90", name=op.f("ck_community_report_lat_range")),
        sa.CheckConstraint("lon BETWEEN -180 AND 180", name=op.f("ck_community_report_lon_range")),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alert.id"],
            name=op.f("fk_community_report_alert_id_alert"),
        ),
        sa.ForeignKeyConstraint(
            ["area_id"], ["area.id"], name=op.f("fk_community_report_area_id_area")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_report")),
    )
    op.create_index(
        "ix_community_report_area_created_at",
        "community_report",
        ["area_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    # The extensions stay installed: other objects in the database may depend on them.
    op.drop_index("ix_community_report_area_created_at", table_name="community_report")
    op.drop_table("community_report")
    op.drop_index("ix_alert_ack_subscription_id", table_name="alert_ack")
    op.drop_table("alert_ack")
    op.drop_index("ix_alert_area_created_at", table_name="alert")
    op.drop_table("alert")
    op.drop_index("ix_risk_score_area_computed_at", table_name="risk_score")
    op.drop_table("risk_score")
    op.drop_index("ix_observation_area_variable_time", table_name="observation")
    op.drop_table("observation")
    op.drop_table("rag_document")
    op.drop_index(
        "ix_push_subscription_area_ids", table_name="push_subscription", postgresql_using="gin"
    )
    op.drop_table("push_subscription")
    op.drop_index("ix_chat_log_session_id", table_name="chat_log")
    op.drop_table("chat_log")
    op.drop_geospatial_index(
        "idx_area_geom", table_name="area", postgresql_using="gist", column_name="geom"
    )
    op.drop_geospatial_table("area")
    op.drop_table("admin_user")
