"""Posities: dagelijkse positie per zoekwoord per klant

- `customer_keyword_positions`: één rij per klant, zoekwoord (`keyword_key`), locatie,
  zoekmachine en dag. `tracker`: prt | dataforseo | ahrefs; `source`: daily | backfill | check.
  `position` leeg = niet in de top 100. De unieke sleutel staat bewust niet op het PRT-id,
  zodat ook DataForSEO en Ahrefs erin passen.

Revision ID: 0083
Revises: 0082
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_keyword_positions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("keyword_key", sa.Text(), nullable=False),
        sa.Column("keyword", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("engine", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("tracker", sa.String(length=20), nullable=False, server_default=sa.text("'prt'")),
        sa.Column("prt_url_term_id", sa.BigInteger(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("volume", sa.Integer(), nullable=True),
        sa.Column("week_ago_position", sa.Integer(), nullable=True),
        sa.Column("month_ago_position", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default=sa.text("'daily'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint(
            "customer_website_id", "keyword_key", "location", "engine", "date",
            name="uq_customer_keyword_positions_day",
        ),
        sa.CheckConstraint(
            "tracker IN ('prt', 'dataforseo', 'ahrefs')",
            name="ck_customer_keyword_positions_tracker",
        ),
        sa.CheckConstraint(
            "source IN ('daily', 'backfill', 'check')",
            name="ck_customer_keyword_positions_source",
        ),
    )
    op.create_index(
        "ix_customer_keyword_positions_customer_date",
        "customer_keyword_positions",
        ["customer_website_id", "date"],
    )


def downgrade() -> None:
    op.drop_index("ix_customer_keyword_positions_customer_date", table_name="customer_keyword_positions")
    op.drop_table("customer_keyword_positions")
