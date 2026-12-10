"""SEO/GEO-scan: robots.txt en aantal sitemap-URL's per scan (overzicht "Wijzigingen")

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Inhoud van robots.txt tijdens de scan (afgekapt) en het aantal URL's uit de sitemaps.
    # NULL voor scans van vóór deze migratie: die doen in de vergelijking niet mee.
    op.add_column("launch_scans", sa.Column("robots_txt", sa.Text(), nullable=True))
    op.add_column("launch_scans", sa.Column("sitemap_url_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("launch_scans", "sitemap_url_count")
    op.drop_column("launch_scans", "robots_txt")
