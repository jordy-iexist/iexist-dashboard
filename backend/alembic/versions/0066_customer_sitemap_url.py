"""klant: handmatige sitemap-URL als terugval voor de scans

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Alleen gebruikt als de scan zelf geen sitemap vindt (robots.txt + standaardadressen).
    op.add_column("customer_websites", sa.Column("sitemap_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_websites", "sitemap_url")
