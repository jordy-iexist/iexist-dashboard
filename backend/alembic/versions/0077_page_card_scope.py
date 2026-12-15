"""Werkvoorraad: één kaart per pagina voor content, en punten kiezen in het voorstel

Kolommen:
- `work_items.scope_keys` (JSON, null): de in een voorstel gekozen itemsleutels van een
  paginakaart; null = alle punten.
- `proposal_items.point_keys` (JSON, null): de gekozen punten van het onderdeel; null = alle.
- `proposal_items.points` (JSON, null): tekst per gekozen punt, lijst
  `{key, label, current_text, proposed_text, approach}`.

Datastap (niet terug te draaien; de downgrade laat hem staan):
- Open `scan`-kaarten met `group_key` `c3_*` waarvan elk item een URL-sleutel heeft (geen `*`)
  worden verwijderd: die punten staan voortaan op de paginakaart (bron `site_changes`). Alleen
  de kaartrijen, niet de actiepunten. Kaarten die in een voorstel staan blijven staan (de sync
  rondt ze af). Gemengde kaarten werkt de sync vanzelf bij.
- De vingerafdruk van open `site_changes`-kaarten wordt leeggemaakt, zodat de sync bij de
  eerstvolgende ronde de nieuwe titel en de `ref.group` per item overneemt.

Revision ID: 0077
Revises: 0076
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

OPEN_STATUSES = "('kans', 'voorstel', 'todo', 'doing', 'review')"


def upgrade() -> None:
    op.add_column("work_items", sa.Column("scope_keys", sa.JSON(), nullable=True))
    op.add_column("proposal_items", sa.Column("point_keys", sa.JSON(), nullable=True))
    op.add_column("proposal_items", sa.Column("points", sa.JSON(), nullable=True))

    op.execute(
        f"""
        DELETE FROM work_items AS w
        WHERE w.source = 'scan'
          AND w.group_key LIKE 'c3\\_%'
          AND w.status IN {OPEN_STATUSES}
          AND json_array_length(COALESCE(w.items, '[]'::json)) > 0
          AND NOT EXISTS (
              SELECT 1 FROM json_array_elements(COALESCE(w.items, '[]'::json)) AS e
              WHERE COALESCE(e ->> 'key', '') IN ('*', '')
          )
          AND NOT EXISTS (SELECT 1 FROM proposal_items AS p WHERE p.work_item_id = w.id)
        """
    )
    op.execute(
        f"UPDATE work_items SET fingerprint = NULL WHERE source = 'site_changes' AND status IN {OPEN_STATUSES}"
    )


def downgrade() -> None:
    # De datastap blijft staan.
    op.drop_column("proposal_items", "points")
    op.drop_column("proposal_items", "point_keys")
    op.drop_column("work_items", "scope_keys")
