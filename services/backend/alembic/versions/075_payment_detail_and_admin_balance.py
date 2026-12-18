from alembic import op
import sqlalchemy as sa


revision = "075"
down_revision = "074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("display_amount", sa.Numeric(20, 8), nullable=True))
    op.add_column("payments", sa.Column("display_currency", sa.String(length=16), nullable=True))
    op.add_column("payments", sa.Column("qr_data", sa.Text(), nullable=True))
    op.add_column("payments", sa.Column("terminal_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE payments
        SET terminal_at = COALESCE(completed_at, provider_confirmed_at, updated_at, created_at)
        WHERE status IN ('failed', 'cancelled')
        """
    )

    op.create_table(
        "admin_balance_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_before", sa.Numeric(12, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(12, 2), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_admin_balance_adjustments_target_created",
        "admin_balance_adjustments",
        ["target_user_id_snapshot", "created_at", "id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    adjustment_count = bind.execute(sa.text("SELECT count(*) FROM admin_balance_adjustments")).scalar_one()
    if adjustment_count:
        raise RuntimeError("Preserve administrator balance audit rows before downgrading revision 075")
    op.drop_index("ix_admin_balance_adjustments_target_created", table_name="admin_balance_adjustments")
    op.drop_table("admin_balance_adjustments")
    op.drop_column("payments", "terminal_at")
    op.drop_column("payments", "qr_data")
    op.drop_column("payments", "display_currency")
    op.drop_column("payments", "display_amount")
