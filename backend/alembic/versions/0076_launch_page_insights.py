"""Fase 3 › pagina: vergelijking met de top 10 en de stand van het herschrijven

Nieuwe tabel `launch_page_insights`, één rij per klant + URL (`url_key`) + focuszoekwoord
(`keyword`, als `keyword_key`). De sleutel is de URL en niet de pagina-id, zodat de vergelijking
een nieuwe scan overleeft. De rij met een leeg zoekwoord bewaart alleen de stand van het
herschrijven per sectie (`rewrite_state`), los van het focuszoekwoord.

Kolommen: `status` (none/queued/serp/fetching/analyzing/done/failed), `error`, `source`
(monitoring/dataforseo), `serp_task` (DataForSEO-taak), `serp` (top 10 met per concurrent
ophaalstatus, on-page en uitsluiting), `own_onpage`, `topics`, `missing_topics`, `paa`,
`fetched_at`, `rewrite_state` en de tijdstempels.

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "launch_page_insights",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url_key", sa.Text(), nullable=False),
        sa.Column("page_url", sa.Text(), nullable=False),
        sa.Column("keyword", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'none'")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=True),
        sa.Column("serp_task", sa.JSON(), nullable=True),
        sa.Column("serp", sa.JSON(), nullable=True),
        sa.Column("own_onpage", sa.JSON(), nullable=True),
        sa.Column("topics", sa.JSON(), nullable=True),
        sa.Column("missing_topics", sa.JSON(), nullable=True),
        sa.Column("paa", sa.JSON(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rewrite_state", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("customer_website_id", "url_key", "keyword", name="uq_launch_page_insights_page"),
        sa.CheckConstraint(
            "status IN ('none', 'queued', 'serp', 'fetching', 'analyzing', 'done', 'failed')",
            name="ck_launch_page_insights_status",
        ),
    )
    op.create_index("ix_launch_page_insights_customer_website_id", "launch_page_insights", ["customer_website_id"])


def downgrade() -> None:
    op.drop_index("ix_launch_page_insights_customer_website_id", table_name="launch_page_insights")
    op.drop_table("launch_page_insights")
