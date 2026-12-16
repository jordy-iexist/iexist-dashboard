"""Aanpassingen doorvoeren in WordPress (Rank Math en Elementor MCP)

Kolommen op `site_changes`:
- `applied_via` (Text, null): `rankmath` of `elementor`; leeg als het punt niet (meer) via het
  dashboard is doorgevoerd.
- `applied_at` (timestamptz, null) en `applied_by` (String(36), null): wanneer en door wie het
  doorvoeren is bevestigd.
- `previous_value` (Text, null): de tekst die vóór het doorvoeren live stond (voor Terugdraaien).
- `apply_detail` (JSON, null): `{site_id, site_name, post_id, route, element_ids, old_texts,
  concept, error, confirmed_by, confirmed_at, preview_url, edit_url, published_at, revert}`.

Revision ID: 0081
Revises: 0080
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("site_changes", sa.Column("applied_via", sa.Text(), nullable=True))
    op.add_column("site_changes", sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("site_changes", sa.Column("applied_by", sa.String(length=36), nullable=True))
    op.add_column("site_changes", sa.Column("previous_value", sa.Text(), nullable=True))
    op.add_column("site_changes", sa.Column("apply_detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("site_changes", "apply_detail")
    op.drop_column("site_changes", "previous_value")
    op.drop_column("site_changes", "applied_by")
    op.drop_column("site_changes", "applied_at")
    op.drop_column("site_changes", "applied_via")
