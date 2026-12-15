"""Sitemap-monitor: logboek per controle

Nieuwe kolom `launch_sitemap_snapshots.run_log` (JSON-lijst, nieuwste eerst): per run
wat er gebeurde (uitgangssituatie, geen wijzigingen, wijzigingen met aantallen, fout,
gestopt, mislukt). Voor "Laatste controles" op het Monitor-overzicht. Bestaande
snapshots beginnen met een lege lijst.

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "launch_sitemap_snapshots",
        sa.Column("run_log", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("launch_sitemap_snapshots", "run_log")
