"""werkvoorraad: moeite per kaart en de kolommen Kans en In voorstel

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Moeite van een kaart: klein | middel | groot. Leeg = nog niet bepaald; de synchronisatie
    # vult hem met de standaard van de bron en overschrijft een gekozen moeite nooit.
    op.add_column("work_items", sa.Column("effort", sa.Text(), nullable=True))
    # Automatische kaarten komen voortaan binnen als kans. Wat nu in Te doen staat en door het
    # dashboard zelf is aangemaakt zonder specialist, wordt een kans; eigen taken, kaarten met
    # een specialist en alles in Bezig en Review blijven staan.
    op.execute(
        """
        UPDATE work_items
        SET status = 'kans'
        WHERE status = 'todo'
          AND source <> 'manual'
          AND assignee_id IS NULL
        """
    )
    # De andere bronnen vullen de moeite bij het eerstvolgende openen van het bord. Search Console
    # synchroniseert maar één keer per week; die kaarten krijgen hun standaard daarom hier
    # (klein, bij meer dan 10 CTR-kansen middel), anders staat er tot maandag 'middel'.
    op.execute(
        """
        UPDATE work_items
        SET effort = CASE WHEN item_count > 10 THEN 'middel' ELSE 'klein' END
        WHERE source = 'search_console'
          AND status NOT IN ('done', 'removed')
        """
    )


def downgrade() -> None:
    # Kans en In voorstel bestaan dan niet meer: die kaarten gaan terug naar Te doen.
    op.execute("UPDATE work_items SET status = 'todo' WHERE status IN ('kans', 'voorstel')")
    op.drop_column("work_items", "effort")
