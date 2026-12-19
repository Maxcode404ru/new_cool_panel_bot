from alembic import op
import sqlalchemy as sa


revision = "128"
down_revision = "127"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remnawave_profile_cleanup_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("remnawave_profile_id", sa.BigInteger(), nullable=False),
        sa.Column("source_user_id", sa.Integer(), nullable=True),
        sa.Column("canonical_user_id", sa.Integer(), nullable=True),
        sa.Column("profile_username", sa.String(length=64), nullable=True),
        sa.Column(
            "reason", sa.String(length=32), server_default="account_merge", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column(
            "attempt_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("claim_token", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("resolution", sa.String(length=32), nullable=True),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "remnawave_profile_id > 0",
            name="ck_remnawave_cleanup_positive_profile_id",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'dispatching', 'completed', 'blocked')",
            name="ck_remnawave_cleanup_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_remnawave_cleanup_attempt_count"
        ),
        sa.ForeignKeyConstraint(
            ["source_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["canonical_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "remnawave_profile_id", name="uq_remnawave_cleanup_profile_id"
        ),
    )
    op.create_index(
        "ix_remnawave_cleanup_status_due",
        "remnawave_profile_cleanup_jobs",
        ["status", "next_attempt_at", "id"],
    )
    op.create_index(
        "ix_remnawave_cleanup_source_user",
        "remnawave_profile_cleanup_jobs",
        ["source_user_id"],
    )
    op.create_index(
        "ix_remnawave_cleanup_canonical_user",
        "remnawave_profile_cleanup_jobs",
        ["canonical_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_remnawave_cleanup_canonical_user",
        table_name="remnawave_profile_cleanup_jobs",
    )
    op.drop_index(
        "ix_remnawave_cleanup_source_user",
        table_name="remnawave_profile_cleanup_jobs",
    )
    op.drop_index(
        "ix_remnawave_cleanup_status_due",
        table_name="remnawave_profile_cleanup_jobs",
    )
    op.drop_table("remnawave_profile_cleanup_jobs")
