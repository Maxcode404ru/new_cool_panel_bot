"""Persist subscription delivery intent independently from the panel request."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "120"
down_revision = "119"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscription_provisioning",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("payment_id", sa.Integer, sa.ForeignKey("payments.id", ondelete="SET NULL"), unique=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), index=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("baseline", JSONB, nullable=False),
        sa.Column("entitlement", JSONB, nullable=False),
        sa.Column("request_snapshot", JSONB, nullable=False),
        sa.Column("dispatch_started_at", sa.DateTime(timezone=True)),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "subscription_balance_debits",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("payment_id", sa.Integer, sa.ForeignKey("payments.id", ondelete="SET NULL"), unique=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), index=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_before", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount >= 0 AND balance_after = balance_before - amount", name="ck_subscription_balance_debit"),
    )
    op.create_index("ix_subscription_provisioning_status_id", "subscription_provisioning", ["status", "id"])
    op.create_index(
        "uq_subscription_provisioning_open_user", "subscription_provisioning", ["user_id"], unique=True,
        postgresql_where=sa.text("status IN ('prepared', 'dispatching', 'reconciliation_required')"),
    )


def downgrade() -> None:
    op.drop_index("uq_subscription_provisioning_open_user", table_name="subscription_provisioning")
    op.drop_index("ix_subscription_provisioning_status_id", table_name="subscription_provisioning")
    op.drop_table("subscription_balance_debits")
    op.drop_table("subscription_provisioning")
