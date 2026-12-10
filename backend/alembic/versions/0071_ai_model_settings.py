"""AI-modellen per functie, voor het hele bureau

Nieuwe tabel `ai_model_settings` (function_key → model). Vult hem met de huidige
env-waarden van de Claude-functies, alleen waar die afwijken van het nieuwe standaardmodel
(claude-sonnet-5-5). Zo blijft bv. de concurrentieanalyse op Opus 5.5 tot iemand dat op het
scherm aanpast. De OpenAI-modelvariabelen gaan niet mee (dat zijn gpt-namen).

Leest bewust `os.environ` en niet de app-instellingen: die velden verdwijnen later.

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-10
"""
import os

import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

DEFAULT_MODEL = "claude-sonnet-5-5"

# (env-variabele, standaard in config.py, function_key)
ENV_SEED = (
    ("ANTHROPIC_MODEL", "claude-opus-5-5", "competitor_analysis"),
    ("CONTENT_BRIEF_MODEL", "claude-sonnet-5-5", "content_brief"),
    ("MONTHLY_REPORT_MODEL", "claude-sonnet-5-5", "monthly_report"),
    ("PROPOSAL_MODEL", "claude-sonnet-5-5", "proposal"),
    ("COMPETITOR_OVERVIEW_MODEL", "claude-sonnet-5-5", "competitor_overview"),
    ("KEYWORD_DETAIL_MODEL", "claude-sonnet-5-5", "keyword_detail"),
    ("RESEARCH_MODEL", "claude-sonnet-5-5", "keyword_research"),
    ("CUSTOMER_PROFILE_MODEL", "claude-sonnet-5-5", "customer_profile"),
    ("ANTHROPIC_AI_VISIBILITY_MODEL", "claude-sonnet-5-5", "ai_visibility"),
    ("GOOGLE_UPDATES_MODEL", "claude-sonnet-5-5", "google_updates"),
    ("COMPETITOR_MONITOR_MODEL", "claude-sonnet-5-5", "competitor_monitor"),
    ("LAUNCH_SCAN_AI_REVIEW_MODEL", "claude-sonnet-5-5", "launch_ai_review"),
)


def seed_rows(environ=None) -> list[dict]:
    """Rijen om in te voegen: alleen waar de (env-)waarde afwijkt van het standaardmodel."""
    env = os.environ if environ is None else environ
    rows = []
    for name, default, key in ENV_SEED:
        # Een lege env-variabele viel in de oude code terug op de standaard van de client.
        value = (env.get(name) or "").strip() or default
        if value != DEFAULT_MODEL:
            rows.append({"function_key": key, "model": value[:100]})
    return rows


def upgrade() -> None:
    table = op.create_table(
        "ai_model_settings",
        sa.Column("function_key", sa.String(length=50), primary_key=True),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
    )
    rows = seed_rows()
    if rows:
        op.bulk_insert(table, rows)


def downgrade() -> None:
    op.drop_table("ai_model_settings")
