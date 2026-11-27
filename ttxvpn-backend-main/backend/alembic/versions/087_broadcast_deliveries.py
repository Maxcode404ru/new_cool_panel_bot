from alembic import op
import sqlalchemy as sa


revision = "087"
down_revision = "086"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("broadcasts", sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("broadcasts", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("broadcasts", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "broadcast_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "broadcast_id", sa.Integer(),
            sa.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("has_media", sa.Boolean(), nullable=False),
        sa.Column("media_asset_id", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_broadcast_deliveries_broadcast_id_id", "broadcast_deliveries", ["broadcast_id", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_broadcast_deliveries_broadcast_id_id", table_name="broadcast_deliveries")
    op.drop_table("broadcast_deliveries")
    op.drop_column("broadcasts", "deleted_at")
    op.drop_column("broadcasts", "edited_at")
    op.drop_column("broadcasts", "revision")
