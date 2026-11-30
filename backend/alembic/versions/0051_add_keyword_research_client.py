"""zoekwoorden: klantversie van het zoekwoordonderzoek

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén rij per klant voor Zoekwoordonderzoek › Klantversie. De vorm van `content` staat in
    # features/keywords/client_schemas.py.
    op.create_table(
        "customer_keyword_research_client",
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'idle'")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("warning", sa.Text(), nullable=True),
        sa.Column("share_token", sa.String(length=43), nullable=True),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content", sa.JSON(), nullable=True),
        sa.Column("source_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_edits", sa.JSON(), nullable=True),
        sa.Column("ai_usage", sa.JSON(), nullable=True),
        sa.Column("prepared_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "ix_customer_keyword_research_client_share_token",
        "customer_keyword_research_client",
        ["share_token"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_customer_keyword_research_client_share_token", table_name="customer_keyword_research_client")
    op.drop_table("customer_keyword_research_client")
