"""zoekwoorden: zoekwoorddetail per klant en zoekwoord

Revision ID: 0049
Revises: 0048
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén rij per klant en zoekwoord voor het scherm Zoekwoorden › Zoekwoorddetail. De vorm van
    # `data` staat in features/keywords/detail_schemas.py.
    op.create_table(
        "customer_keyword_details",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("keyword", sa.Text(), nullable=False),
        sa.Column("keyword_key", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'idle'")),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column("ahrefs_units", sa.Integer(), nullable=True),
        sa.Column("ai_usage", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("customer_website_id", "keyword_key", name="uq_customer_keyword_details_key"),
    )
    op.create_index(
        "ix_customer_keyword_details_customer_website_id",
        "customer_keyword_details",
        ["customer_website_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_customer_keyword_details_customer_website_id", table_name="customer_keyword_details")
    op.drop_table("customer_keyword_details")
