"""zoekwoorden: omzetpotentieel bewaart de Ahrefs-ophaling per klant

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # De Ahrefs-zoekwoorden (positie 1–50, hooguit 200) voor Zoekwoorden › Omzetpotentieel. Ze
    # worden na 30 dagen of met de knop "Ahrefs vernieuwen" opnieuw opgehaald; bij een fout blijft
    # de vorige stand staan en staat de melding in `ahrefs_error`. Vorm: zie
    # features/keywords/services/potential_collect.py.
    op.add_column("customer_keyword_potential", sa.Column("ahrefs_rows", sa.JSON(), nullable=True))
    op.add_column("customer_keyword_potential", sa.Column("ahrefs_target", sa.Text(), nullable=True))
    op.add_column("customer_keyword_potential", sa.Column("ahrefs_country", sa.Text(), nullable=True))
    op.add_column(
        "customer_keyword_potential",
        sa.Column("ahrefs_units", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "customer_keyword_potential", sa.Column("ahrefs_fetched_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("customer_keyword_potential", sa.Column("ahrefs_error", sa.Text(), nullable=True))


def downgrade() -> None:
    for name in ("ahrefs_error", "ahrefs_fetched_at", "ahrefs_units", "ahrefs_country", "ahrefs_target",
                 "ahrefs_rows"):
        op.drop_column("customer_keyword_potential", name)
