"""werkvoorraad: voorstellen voor de klant (akkoordlijst)

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eén voorstel per keer dat een medewerker kansen van één klant kiest. Status:
    # writing | concept | shared | answered | failed. `updated_at` is tijdens `writing` het
    # levensteken van de taak. De openbare link werkt bij `shared` en `answered`.
    op.create_table(
        "proposals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "customer_website_id",
            sa.String(length=36),
            sa.ForeignKey("customer_websites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'writing'")),
        sa.Column("intro", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("reply_by", sa.Date(), nullable=True),
        sa.Column("share_token", sa.String(length=43), nullable=False),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_name", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("warning", sa.Text(), nullable=True),
        sa.Column("ai_usage", sa.JSON(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_proposals_customer_website_id", "proposals", ["customer_website_id"])
    op.create_index("ix_proposals_share_token", "proposals", ["share_token"], unique=True)

    # Eén onderdeel per kaart. `work_item_id` wordt leeg als de kaart verdwijnt (eigen taak
    # verwijderd); `choice` is de keuze van de klant, `resolution` de afhandeling van een Vraag.
    op.create_table(
        "proposal_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "proposal_id",
            sa.String(length=36),
            sa.ForeignKey("proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "work_item_id",
            sa.String(length=36),
            sa.ForeignKey("work_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("current_text", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("proposed_text", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("impact", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("choice", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("chosen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.String(length=36), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("card_fingerprint", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("proposal_id", "work_item_id", name="uq_proposal_items_card"),
    )
    op.create_index("ix_proposal_items_proposal_id", "proposal_items", ["proposal_id"])
    op.create_index("ix_proposal_items_work_item_id", "proposal_items", ["work_item_id"])


def downgrade() -> None:
    op.drop_index("ix_proposal_items_work_item_id", table_name="proposal_items")
    op.drop_index("ix_proposal_items_proposal_id", table_name="proposal_items")
    op.drop_table("proposal_items")
    op.drop_index("ix_proposals_share_token", table_name="proposals")
    op.drop_index("ix_proposals_customer_website_id", table_name="proposals")
    op.drop_table("proposals")
