"""Klanten: vaste soort (klant, affiliate, lead)

Nieuwe kolom `customer_websites.kind` naast de vrije branche/categorie: "klant",
"affiliate" (affiliate/intern) of "lead". Bestaande klanten worden "klant"; een
CHECK-constraint houdt de waarde binnen de drie soorten.

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "customer_websites",
        sa.Column("kind", sa.String(20), nullable=False, server_default=sa.text("'klant'")),
    )
    op.create_check_constraint(
        "ck_customer_websites_kind",
        "customer_websites",
        "kind IN ('klant', 'affiliate', 'lead')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_customer_websites_kind", "customer_websites", type_="check")
    op.drop_column("customer_websites", "kind")
