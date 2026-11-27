from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "084"
down_revision = "083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remnawave_sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        prefixes=["UNLOGGED"],
    )
    op.create_table(
        "remnawave_panel_user_stage",
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("remnawave_user_id", sa.Integer(), primary_key=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        prefixes=["UNLOGGED"],
    )
    op.create_table(
        "remnawave_hwid_device_stage",
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("row_number", sa.BigInteger(), primary_key=True),
        sa.Column("remnawave_user_id", sa.Integer(), nullable=False),
        sa.Column("hwid", sa.String(length=128), nullable=False),
        sa.Column("platform", sa.String(length=64), nullable=True),
        sa.Column("os_version", sa.String(length=64), nullable=True),
        sa.Column("device_model", sa.String(length=128), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("request_ip", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        prefixes=["UNLOGGED"],
    )
    op.create_table(
        "remnawave_user_ip_stage",
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("remnawave_sync_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("remnawave_user_id", sa.Integer(), primary_key=True),
        sa.Column("ip", sa.String(length=64), primary_key=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        prefixes=["UNLOGGED"],
    )


def downgrade() -> None:
    op.drop_table("remnawave_user_ip_stage")
    op.drop_table("remnawave_hwid_device_stage")
    op.drop_table("remnawave_panel_user_stage")
    op.drop_table("remnawave_sync_runs")
