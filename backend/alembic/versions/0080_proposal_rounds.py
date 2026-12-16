"""Voorstel aanvullen na akkoord: rondes

Kolommen:
- `proposals.round` (int, standaard 1): de huidige ronde. Na "Punten toevoegen" +1.
- `proposals.rounds` (JSON, null): de afgeronde eerdere rondes, oudste eerst, als
  `[{round, shared_at, submitted_at, submitted_name, reply_by, items}]` (`items`: de stand van
  de aangevulde onderdelen vóór de aanvulling, voor "Aanvulling intrekken").
- `proposal_items.round` (int, standaard 1): de ronde waarin het onderdeel voor het laatst iets
  nieuws kreeg. Per punt in `proposal_items.points` staat `round` (zonder: ronde 1).

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("proposals", sa.Column("round", sa.Integer(), nullable=False, server_default=sa.text("1")))
    op.add_column("proposals", sa.Column("rounds", sa.JSON(), nullable=True))
    op.add_column("proposal_items", sa.Column("round", sa.Integer(), nullable=False, server_default=sa.text("1")))


def downgrade() -> None:
    op.drop_column("proposal_items", "round")
    op.drop_column("proposals", "rounds")
    op.drop_column("proposals", "round")
