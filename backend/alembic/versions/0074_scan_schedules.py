"""Automatische scans per klant: planningen, meldingen en hoofdschakelaar

- `customer_websites.auto_scans_enabled` (standaard uit): hoofdschakelaar per klant.
- `scan_schedules`: per klant en soort scan het ritme, de dag, de tijd en de laatste run.
  Geen rij = uit; alles staat standaard uit.
- `notifications`: meldingen in het belletje (bureaubreed).
- `users.notifications_seen_at`: meldingen daarna tellen als ongelezen.

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "customer_websites",
        sa.Column("auto_scans_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "users",
        sa.Column("notifications_seen_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "scan_schedules",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scan_type", sa.String(length=40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("cadence", sa.String(length=20), nullable=False, server_default=sa.text("'weekly'")),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("day_of_month", sa.Integer(), nullable=True),
        sa.Column("time_of_day", sa.String(length=5), nullable=False, server_default=sa.text("'06:00'")),
        sa.Column("anchor_date", sa.Date(), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=20), nullable=True),
        sa.Column("last_message", sa.Text(), nullable=True),
        sa.Column("last_ref_id", sa.String(length=64), nullable=True),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("customer_website_id", "scan_type", name="uq_scan_schedules_customer_type"),
        sa.CheckConstraint(
            "scan_type IN ('seo_phase1', 'seo_phase2', 'seo_phase3', 'seo_phase4', 'keyword_competitors', "
            "'content_gap', 'competitor_analysis', 'monthly_report')",
            name="ck_scan_schedules_scan_type",
        ),
        sa.CheckConstraint(
            "cadence IN ('weekly', 'biweekly', 'monthly', 'quarterly')",
            name="ck_scan_schedules_cadence",
        ),
        sa.CheckConstraint(
            "weekday IS NULL OR (weekday BETWEEN 0 AND 6)",
            name="ck_scan_schedules_weekday",
        ),
        sa.CheckConstraint(
            "day_of_month IS NULL OR (day_of_month BETWEEN 1 AND 28)",
            name="ck_scan_schedules_day_of_month",
        ),
        sa.CheckConstraint(
            "last_status IS NULL OR last_status IN ('queued', 'completed', 'failed', 'skipped')",
            name="ck_scan_schedules_last_status",
        ),
    )
    op.create_index("ix_scan_schedules_customer_website_id", "scan_schedules", ["customer_website_id"])
    op.create_index("ix_scan_schedules_next_run_at", "scan_schedules", ["next_run_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("link", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_notifications_customer_website_id", "notifications", ["customer_website_id"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_customer_website_id", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_scan_schedules_next_run_at", table_name="scan_schedules")
    op.drop_index("ix_scan_schedules_customer_website_id", table_name="scan_schedules")
    op.drop_table("scan_schedules")
    op.drop_column("users", "notifications_seen_at")
    op.drop_column("customer_websites", "auto_scans_enabled")
