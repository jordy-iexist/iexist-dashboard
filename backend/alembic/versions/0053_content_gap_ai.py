"""zoekwoorden: AI-filter, teruggezette zoekwoorden en selectie bij de content gap

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-02
"""
import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keuzes van de specialist op Zoekwoorden › Content gap (blijven staan bij een nieuwe run) en
    # het Claude-verbruik van het AI-filter. De vorm van `data` staat in
    # features/keywords/gap_schemas.py.
    op.add_column("customer_keyword_gaps", sa.Column("overrides", sa.JSON(), nullable=True))
    op.add_column("customer_keyword_gaps", sa.Column("selection", sa.JSON(), nullable=True))
    op.add_column("customer_keyword_gaps",
                  sa.Column("choices_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("customer_keyword_gaps", sa.Column("ai_usage", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_keyword_gaps", "ai_usage")
    op.drop_column("customer_keyword_gaps", "choices_updated_at")
    op.drop_column("customer_keyword_gaps", "selection")
    op.drop_column("customer_keyword_gaps", "overrides")
