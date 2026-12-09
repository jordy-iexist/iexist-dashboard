"""maandrapport: delen met de klant via een openbare link

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # `share_token` (`secrets.token_urlsafe(32)`) wordt bij het eerste delen gemaakt en blijft
    # daarna gelijk. `shared_at` null = niet gedeeld (de openbare link geeft 404).
    # `first_viewed_at` = eerste keer dat de klant de pagina opende.
    op.add_column("monthly_reports", sa.Column("share_token", sa.String(length=43), nullable=True))
    op.add_column("monthly_reports", sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("monthly_reports", sa.Column("first_viewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_monthly_reports_share_token", "monthly_reports", ["share_token"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_monthly_reports_share_token", table_name="monthly_reports")
    op.drop_column("monthly_reports", "first_viewed_at")
    op.drop_column("monthly_reports", "shared_at")
    op.drop_column("monthly_reports", "share_token")
