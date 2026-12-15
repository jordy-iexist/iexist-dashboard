"""AI-zichtbaarheid: wekelijkse meting per klant aan of uit

Nieuwe kolom `customer_websites.ai_visibility_weekly_enabled` (standaard aan). De wekelijkse
meting (features/ai_visibility/worker/weekly.py) slaat klanten over waarvoor hij uit staat. De
standaard aan houdt het huidige gedrag gelijk: wie nu gemeten wordt, blijft gemeten worden. De
knop Vernieuwen op het scherm AI-zichtbaarheid werkt los van deze schakelaar.

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "customer_websites",
        sa.Column("ai_visibility_weekly_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("customer_websites", "ai_visibility_weekly_enabled")
