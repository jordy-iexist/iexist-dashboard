"""competitor-monitor: ophaalstatus per concurrentpagina per run

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Per opgehaalde concurrentpagina `{url, domain, ok, error}` (`RunPage` in
    # features/competitor_monitor/schemas.py), voor het scherm Monitoring › Controles. Leeg bij
    # runs van vóór deze kolom: daar is de reden van "niet op te halen" niet bewaard.
    op.add_column("competitor_monitor_runs", sa.Column("pages", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("competitor_monitor_runs", "pages")
