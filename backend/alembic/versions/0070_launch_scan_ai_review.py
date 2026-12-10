"""SEO/GEO-scan: stand van de AI-beoordeling per pagina in de nulmeting

Revision ID: 0070
Revises: 0069
Create Date: 2026-12-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # {status, done, total, failed_pages, started_at, finished_at, error, ...}; NULL = nooit gestart.
    op.add_column("launch_scans", sa.Column("ai_review", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("launch_scans", "ai_review")
