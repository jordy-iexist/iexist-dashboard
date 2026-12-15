"""Voorstel: de klant kiest per punt van een paginaonderdeel

Kolom:
- `proposal_items.point_choices` (JSON, null): keuze van de klant per punt van een onderdeel met
  punten (paginakaart), `{point_key: {choice, comment, chosen_at, resolution, resolved_at}}`.
  `choice`, `comment`, `chosen_at`, `resolution` en `resolved_at` van het onderdeel zelf blijven
  gevuld als samenvatting, zodat tellers en open vragen ongewijzigd werken.

Revision ID: 0078
Revises: 0077
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("proposal_items", sa.Column("point_choices", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("proposal_items", "point_choices")
