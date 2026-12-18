"""Preserve authenticated callbacks that arrive while invoices are created."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "115"
down_revision = "114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("invoice_dispatch_started_at", sa.DateTime(timezone=True)))
    op.create_table(
        "invoice_callbacks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(256), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("payload", JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "external_id", "fingerprint", name="uq_invoice_callback_identity"),
    )



def downgrade() -> None:
    op.drop_table("invoice_callbacks")
    op.drop_column("payments", "invoice_dispatch_started_at")
