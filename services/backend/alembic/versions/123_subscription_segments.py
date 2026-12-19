"""Add storage for ordered subscription terms and their gift sources.

Segments are deliberately not backfilled until the transition and panel-delivery
paths can create and settle them atomically with the existing entitlement.
"""

from alembic import op
import sqlalchemy as sa

revision = "123"
down_revision = "122"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("subscription_segments_accounted_at", sa.DateTime(timezone=True)))
    op.create_table(
        "subscription_segments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.BigInteger, nullable=False),
        sa.Column("remaining_seconds", sa.BigInteger, nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("remaining_seconds > 0", name="ck_subscription_segment_positive"),
        sa.CheckConstraint("origin IN ('personal', 'gift')", name="ck_subscription_segment_origin"),
        sa.UniqueConstraint("user_id", "position", name="uq_subscription_segment_position"),
    )
    op.create_table(
        "subscription_segment_gifts",
        sa.Column("segment_id", sa.Integer, sa.ForeignKey("subscription_segments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("gift_id", sa.Integer, sa.ForeignKey("gift_codes.id", ondelete="RESTRICT"), primary_key=True),
    )
    op.create_index("ix_subscription_segment_gifts_gift_id", "subscription_segment_gifts", ["gift_id"])
    op.create_table(
        "gift_refund_holds",
        sa.Column("gift_id", sa.Integer, sa.ForeignKey("gift_codes.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("payment_id", sa.Integer, sa.ForeignKey("payments.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_gift_refund_holds_payment_id", "gift_refund_holds", ["payment_id"])
    # Preserve the actual refunded provider payment, including shortfall
    # purchases where the gift itself was paid from the internal balance.
    op.execute("""
        INSERT INTO gift_refund_holds (gift_id, payment_id)
        SELECT g.id, p.id FROM gift_codes AS g
        JOIN payments AS p ON (p.id = g.payment_id OR p.pending_purchase_result_payment_id = g.payment_id)
        JOIN payments AS child ON child.id = g.payment_id
        WHERE g.activated_by_user_id IS NOT NULL AND p.status = 'refunded'
          AND ((p.provider = 'cispay' AND p.provider_dispute_status = 'REFUNDED')
            OR (p.provider = 'platega' AND p.provider_dispute_status = 'CHARGEBACKED'))
          AND ((p.id = child.id AND p.payment_type = 'gift') OR
               (p.pending_purchase_result_payment_id = child.id AND p.pending_purchase_is_gift
                AND child.provider = 'balance' AND child.payment_type = 'gift' AND child.status = 'completed'
                AND child.user_id = p.user_id))
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM subscription_segments)
               OR EXISTS (SELECT 1 FROM gift_refund_holds)
               OR EXISTS (SELECT 1 FROM users WHERE subscription_segments_accounted_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot drop subscription segments while entitlement data exists';
            END IF;
        END $$
    """)
    op.drop_index("ix_gift_refund_holds_payment_id", table_name="gift_refund_holds")
    op.drop_table("gift_refund_holds")
    op.drop_index("ix_subscription_segment_gifts_gift_id", table_name="subscription_segment_gifts")
    op.drop_table("subscription_segment_gifts")
    op.drop_table("subscription_segments")
    op.drop_column("users", "subscription_segments_accounted_at")
