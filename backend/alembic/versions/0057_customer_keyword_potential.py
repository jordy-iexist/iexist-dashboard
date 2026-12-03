"""zoekwoorden: omzetpotentieel per klant (aannames en eigen doel/uren per zoekwoord)

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén rij per klant voor het scherm Zoekwoorden › Omzetpotentieel. De vorm van `assumptions`
    # en `overrides` staat in features/keywords/potential_schemas.py; de berekening zelf wordt niet
    # opgeslagen.
    op.create_table(
        "customer_keyword_potential",
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("assumptions", sa.JSON(), nullable=True),
        sa.Column("overrides", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("customer_keyword_potential")
