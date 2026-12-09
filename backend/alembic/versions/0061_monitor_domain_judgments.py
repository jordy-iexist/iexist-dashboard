"""competitor-monitor: oordeel van Claude per domein (concurrent of niet) per klant

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Per domein uit de monitoring-top 10 dat nog nergens beoordeeld was: `{is_competitor, reason,
    # judged_at}` (`DomainJudgment` in features/competitor_monitor/schemas.py). Claude beoordeelt
    # elk domein één keer per klant; een handmatige keuze in Zoekwoorden › Concurrenten gaat voor.
    op.add_column(
        "competitor_monitor_settings",
        sa.Column("domain_judgments", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("competitor_monitor_settings", "domain_judgments")
