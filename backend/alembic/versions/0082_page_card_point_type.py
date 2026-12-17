"""Werkvoorraad: c3-sleutel per punt op een paginakaart

Geen schemawijziging. De sync zet voortaan `ref.type` (de c3-sleutel, `issue_type` of
`item_key`) op elk item van een `site_changes`-kaart, zodat een punt naar de contentpagina kan
linken (`?tab=verbeterpunten&punt=<c3-sleutel>`). De vingerafdruk telt alleen de itemsleutels en
de ernst, dus bestaande kaarten krijgen de nieuwe ref niet vanzelf.

Datastap: de vingerafdruk van open `site_changes`-kaarten wordt leeggemaakt, zodat de sync bij
de eerstvolgende ronde de items overneemt (zoals in 0077). De nieuwe vingerafdruk is gelijk aan
de oude, dus een voorstel ziet de kaart daarna niet als gewijzigd. De downgrade doet niets.

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-17
"""
from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

OPEN_STATUSES = "('kans', 'voorstel', 'todo', 'doing', 'review')"


def upgrade() -> None:
    op.execute(
        f"UPDATE work_items SET fingerprint = NULL WHERE source = 'site_changes' AND status IN {OPEN_STATUSES}"
    )


def downgrade() -> None:
    # De datastap blijft staan.
    pass
