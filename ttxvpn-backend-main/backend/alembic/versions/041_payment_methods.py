from alembic import op
import sqlalchemy as sa

revision = "041"
down_revision = "040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_methods",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("method_key", sa.String(length=32), nullable=False),
        sa.Column("display_name_ru", sa.String(length=64), nullable=False),
        sa.Column("display_name_en", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("scope", sa.String(length=8), nullable=False, server_default="both"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("min_amount_rub", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("markup_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("provider", "method_key", name="uq_payment_method_provider_key"),
    )

    op.create_table(
        "payment_method_options",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "payment_method_id", sa.Integer(),
            sa.ForeignKey("payment_methods.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("option_key", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("min_amount_rub", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("markup_percent", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("payment_method_id", "option_key", name="uq_payment_method_option_key"),
    )
    op.create_index("ix_payment_method_options_payment_method_id", "payment_method_options", ["payment_method_id"])

    op.add_column("payments", sa.Column(
        "pending_purchase_plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="SET NULL"), nullable=True,
    ))
    op.add_column("payments", sa.Column(
        "pending_purchase_period_id", sa.Integer(),
        sa.ForeignKey("plan_periods.id", ondelete="SET NULL"), nullable=True,
    ))
    op.add_column("payments", sa.Column("pending_purchase_promo_code", sa.String(length=64), nullable=True))
    op.add_column(
        "payments", sa.Column("pending_purchase_consumed_at", sa.DateTime(timezone=True), nullable=True)
    )

def downgrade() -> None:
    op.drop_column("payments", "pending_purchase_consumed_at")
    op.drop_column("payments", "pending_purchase_promo_code")
    op.drop_column("payments", "pending_purchase_period_id")
    op.drop_column("payments", "pending_purchase_plan_id")
    op.drop_index("ix_payment_method_options_payment_method_id", table_name="payment_method_options")
    op.drop_table("payment_method_options")
    op.drop_table("payment_methods")
