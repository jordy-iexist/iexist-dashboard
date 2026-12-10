"""SEO/GEO-scan fase 1: extra gegevens per pagina (koppenvolgorde, opvultekst, grote afbeeldingen)

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Dict met o.a. "heading_levels", "placeholder_text" en "large_images"; NULL voor scans
    # van vóór deze migratie (en leeg voor pagina's zonder HTML).
    op.add_column("launch_scan_pages", sa.Column("facts", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("launch_scan_pages", "facts")
