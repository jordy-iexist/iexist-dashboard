"""google-updates: ranking-updates uit de statusfeed van Google Search

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén rij per ranking-update uit https://status.search.google.com/incidents.json (dagelijks
    # om 06:30 en via de knop "Nu ophalen"); rijen worden nooit verwijderd. De vormen van de
    # JSON-kolommen staan bij het model `GoogleUpdate` in app/db/models.py.
    op.create_table(
        "google_updates",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("announced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("feed_modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("summary_state", sa.String(length=20), nullable=True),
        sa.Column("summary_message", sa.Text(), nullable=True),
        sa.Column("summary_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("impact", sa.JSON(), nullable=True),
        sa.Column("impact_state", sa.String(length=30), nullable=True),
        sa.Column("impact_message", sa.Text(), nullable=True),
        sa.Column("impact_window", sa.JSON(), nullable=True),
        sa.Column("impact_measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_google_updates_status", "google_updates", ["status"])


def downgrade() -> None:
    op.drop_index("ix_google_updates_status", table_name="google_updates")
    op.drop_table("google_updates")
