from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "126"
down_revision = "125"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_employees",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("campaign_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index("ix_admin_employees_role", "admin_employees", ["role"])
    op.add_column("bulk_action_jobs", sa.Column("actor_user_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_bulk_action_jobs_actor_user_id",
        "bulk_action_jobs", "users", ["actor_user_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_bulk_action_jobs_actor_user_id", "bulk_action_jobs", type_="foreignkey")
    op.drop_column("bulk_action_jobs", "actor_user_id")
    op.drop_index("ix_admin_employees_role", table_name="admin_employees")
    op.drop_table("admin_employees")
