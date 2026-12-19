"""Preserve the paid device entitlement while autopay is in flight."""

from alembic import op
import sqlalchemy as sa

revision = "124"
down_revision = "123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Old workers can already have overwritten the purchased device count.
    # Stop old workers before this migration; no snapshot can reconstruct it.
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE autopay_attempts IN ACCESS EXCLUSIVE MODE"))
    unresolved = connection.execute(sa.text(
        "SELECT 1 FROM autopay_attempts WHERE status IN "
        "('charging', 'charged_pending_provision', 'autopay_reconciliation_required') LIMIT 1"
    )).scalar()
    if unresolved:
        raise RuntimeError("Drain and reconcile in-flight legacy autopay attempts before upgrade 124")
    op.add_column("autopay_attempts", sa.Column("addon_snapshot_recorded", sa.Boolean(), nullable=False,
                                               server_default=sa.false()))
    op.add_column("autopay_attempts", sa.Column("addon_baseline_count", sa.Integer()))
    op.add_column("autopay_attempts", sa.Column("addon_baseline_pending_count", sa.Integer()))
    op.add_column("autopay_attempts", sa.Column("addon_baseline_expires_at", sa.DateTime(timezone=True)))
    op.add_column("autopay_attempts", sa.Column("panel_dispatch_started", sa.Boolean(), nullable=False,
                                               server_default=sa.false()))


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE autopay_attempts IN ACCESS EXCLUSIVE MODE"))
    pending = connection.execute(sa.text(
        "SELECT 1 FROM autopay_attempts WHERE (addon_snapshot_recorded OR panel_dispatch_started) "
        "AND status IN ('charging', 'charged_pending_provision', 'autopay_reconciliation_required') LIMIT 1"
    )).scalar()
    if pending:
        raise RuntimeError("Cannot discard an in-flight autopay device entitlement snapshot")
    op.drop_column("autopay_attempts", "panel_dispatch_started")
    op.drop_column("autopay_attempts", "addon_baseline_expires_at")
    op.drop_column("autopay_attempts", "addon_baseline_pending_count")
    op.drop_column("autopay_attempts", "addon_baseline_count")
    op.drop_column("autopay_attempts", "addon_snapshot_recorded")
