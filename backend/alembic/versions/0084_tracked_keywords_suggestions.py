"""Posities: gevolgde zoekwoorden en voorstellen

- `customer_tracked_keywords`: de zoekwoorden die per klant gevolgd worden, met de tracker
  (prt | dataforseo | ahrefs) en de status (active | pending | failed | removed). Uniek per klant,
  zoekwoord, locatie en apparaat zolang de status niet removed is (partiële index).
- `customer_keyword_suggestions`: voorgestelde zoekwoorden (groep found | opportunities, status
  open | added | dismissed), één rij per klant en zoekwoord.
- `customer_keyword_suggestion_runs`: de staat van de laatste keer Vernieuwen per klant.

Revision ID: 0084
Revises: 0083
Create Date: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def _customer_fk() -> sa.Column:
    return sa.Column(
        "customer_website_id",
        sa.String(length=36),
        sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    ]


def upgrade() -> None:
    op.create_table(
        "customer_tracked_keywords",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _customer_fk(),
        sa.Column("keyword", sa.Text(), nullable=False),
        sa.Column("keyword_key", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=False, server_default=sa.text("'Nederland'")),
        sa.Column("device", sa.String(length=20), nullable=False, server_default=sa.text("'desktop'")),
        sa.Column("tracker", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'active'")),
        sa.Column("origin", sa.String(length=40), nullable=False, server_default=sa.text("'manual'")),
        sa.Column("prt_url_term_id", sa.BigInteger(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.String(length=36), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
        sa.CheckConstraint(
            "tracker IN ('prt', 'dataforseo', 'ahrefs')", name="ck_customer_tracked_keywords_tracker"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'pending', 'failed', 'removed')", name="ck_customer_tracked_keywords_status"
        ),
        sa.CheckConstraint("device IN ('desktop', 'mobile')", name="ck_customer_tracked_keywords_device"),
    )
    op.create_index(
        "uq_customer_tracked_keywords_live",
        "customer_tracked_keywords",
        ["customer_website_id", "keyword_key", "location", "device"],
        unique=True,
        postgresql_where=sa.text("status <> 'removed'"),
    )
    op.create_index("ix_customer_tracked_keywords_tracker", "customer_tracked_keywords", ["tracker", "status"])

    op.create_table(
        "customer_keyword_suggestions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _customer_fk(),
        sa.Column("keyword", sa.Text(), nullable=False),
        sa.Column("keyword_key", sa.Text(), nullable=False),
        sa.Column("group", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("service", sa.Text(), nullable=True),
        sa.Column("priority", sa.String(length=10), nullable=False, server_default=sa.text("'medium'")),
        sa.Column("sources", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("volume", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("position_source", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'open'")),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
        sa.UniqueConstraint("customer_website_id", "keyword_key", name="uq_customer_keyword_suggestions_key"),
        sa.CheckConstraint("\"group\" IN ('found', 'opportunities')", name="ck_customer_keyword_suggestions_group"),
        sa.CheckConstraint(
            "status IN ('open', 'added', 'dismissed')", name="ck_customer_keyword_suggestions_status"
        ),
        sa.CheckConstraint(
            "priority IN ('high', 'medium', 'low')", name="ck_customer_keyword_suggestions_priority"
        ),
    )

    op.create_table(
        "customer_keyword_suggestion_runs",
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'running'")),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("ai", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("ai_usage", sa.JSON(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        *_stamps(),
    )


def downgrade() -> None:
    op.drop_table("customer_keyword_suggestion_runs")
    op.drop_table("customer_keyword_suggestions")
    op.drop_index("ix_customer_tracked_keywords_tracker", table_name="customer_tracked_keywords")
    op.drop_index("uq_customer_tracked_keywords_live", table_name="customer_tracked_keywords")
    op.drop_table("customer_tracked_keywords")
