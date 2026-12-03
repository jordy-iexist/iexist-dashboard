"""vindbaarheid: Claude-analyse en taken bij AI-zichtbaarheid

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `analysis`: de cache van de Claude-analyse van de antwoorden (merken, sentiment, onderwerpen),
    # zie features/ai_visibility/services/analyze.py. `tasks`: per adviespunt de kaart op de
    # werkvoorraad (voor het advies; nog leeg).
    op.add_column("customer_ai_visibility", sa.Column("analysis", sa.JSON(), nullable=True))
    op.add_column("customer_ai_visibility", sa.Column("tasks", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_ai_visibility", "tasks")
    op.drop_column("customer_ai_visibility", "analysis")
