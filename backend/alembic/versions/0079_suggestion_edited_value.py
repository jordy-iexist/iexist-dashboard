"""Fase 3: een AI-voorstel zelf aanpassen voordat het naar de klant gaat

Kolommen op `launch_content_suggestions`:
- `edited_value` (Text, null): de aangepaste tekst van een medewerker. `proposed_value` blijft
  het origineel van de AI (de sleutel in `site_changes` rekent daar soms mee).
- `edited_by` (String(36), null) en `edited_at` (timestamptz, null): wie en wanneer.

Revision ID: 0079
Revises: 0078
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("launch_content_suggestions", sa.Column("edited_value", sa.Text(), nullable=True))
    op.add_column("launch_content_suggestions", sa.Column("edited_by", sa.String(length=36), nullable=True))
    op.add_column(
        "launch_content_suggestions",
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("launch_content_suggestions", "edited_at")
    op.drop_column("launch_content_suggestions", "edited_by")
    op.drop_column("launch_content_suggestions", "edited_value")
