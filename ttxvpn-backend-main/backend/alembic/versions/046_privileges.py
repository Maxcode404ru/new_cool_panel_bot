from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "046"
down_revision = "045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "privileges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("auto_assign_min_topup", sa.Numeric(12, 2), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "privilege_plan_discounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "privilege_id", sa.Integer(),
            sa.ForeignKey("privileges.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("discount_percent", sa.Integer(), nullable=False),
        sa.Column("period_ids", postgresql.ARRAY(sa.Integer()), nullable=False, server_default="{}"),
        sa.UniqueConstraint("privilege_id", "plan_id", name="uq_privilege_plan_discount"),
    )

    op.add_column(
        "plans", sa.Column("privilege_ids", postgresql.ARRAY(sa.Integer()), nullable=False, server_default="{}")
    )

    conn = op.get_bind()
    base_id = conn.execute(
        sa.text("INSERT INTO privileges (name, is_default, sort_order) VALUES ('BASE', true, 0) RETURNING id")
    ).scalar_one()

    op.add_column("users", sa.Column("privilege_id", sa.Integer(), nullable=True, server_default="1"))
    conn.execute(sa.text("UPDATE users SET privilege_id = :base_id"), {"base_id": base_id})
    op.alter_column("users", "privilege_id", nullable=False)
    op.create_foreign_key("fk_users_privilege_id", "users", "privileges", ["privilege_id"], ["id"])

    op.drop_column("users", "privilege_tier")


def downgrade() -> None:
    op.add_column("users", sa.Column("privilege_tier", sa.String(length=16), nullable=True, server_default="BASE"))
    op.execute("UPDATE users SET privilege_tier = 'BASE'")
    op.alter_column("users", "privilege_tier", server_default=None)

    op.drop_constraint("fk_users_privilege_id", "users", type_="foreignkey")
    op.drop_column("users", "privilege_id")
    op.drop_column("plans", "privilege_ids")
    op.drop_table("privilege_plan_discounts")
    op.drop_table("privileges")
