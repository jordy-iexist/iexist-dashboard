"""SEO/GEO-scan: stand van de browsercontrole na de nulmeting

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # {status, done, total, failed_pages, started_at, finished_at, error}; NULL voor oudere scans.
    op.add_column("launch_scans", sa.Column("browser_check", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("launch_scans", "browser_check")
