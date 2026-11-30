"""zoekwoorden: zoekwoordkansen per klant + auto_brief op de concurrentieanalyse

Revision ID: 0048
Revises: 0047
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén rij per klant voor het scherm Zoekwoorden › Zoekwoordkansen. De vorm van `data` en
    # `weights` staat in features/keywords/opportunity_schemas.py.
    op.create_table(
        "customer_keyword_opportunities",
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'idle'")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("target", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=True),
        sa.Column("weights", sa.JSON(), nullable=True),
        sa.Column("ahrefs_units", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("ai_usage", sa.JSON(), nullable=True),
        sa.Column("source_gap_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    # Briefs automatisch na de concurrentieanalyse ("Briefs maken" op Zoekwoordkansen).
    op.add_column(
        "competitor_analyses",
        sa.Column("auto_brief", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("competitor_analyses", "auto_brief")
    op.drop_table("customer_keyword_opportunities")
