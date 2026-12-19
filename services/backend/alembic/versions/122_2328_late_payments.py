"""Keep canceled and AML-held 2328 invoices available for reconciliation."""

from alembic import op

revision = "122"
down_revision = "121"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE payments
        SET status = 'reconciliation', provider_dispute_status = COALESCE(provider_confirmed_status, 'legacy_timeout'),
            provider_dispute_at = now(), status_check_requested_at = NULL
        WHERE provider = '2328pay' AND status IN ('failed', 'pending')
          AND (provider_confirmed_status IN ('cancel', 'aml_lock', 'refund_process', 'refund_paid', 'refund_fail')
               OR (provider_confirmed_status IS NULL AND confirmation_method = 'timeout'))
    """)


def downgrade() -> None:
    # Do not silently restore a terminal state that can discard a late payment.
    pass
