from alembic import op
import sqlalchemy as sa


revision = "081"
down_revision = "080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("white_lists_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "plan_location_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
    )
    op.create_index("ix_plan_location_categories_plan_id", "plan_location_categories", ["plan_id"])
    op.create_table(
        "plan_locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("plan_location_categories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("icon_source_url", sa.String(2048)),
        sa.Column("icon_data", sa.LargeBinary()),
        sa.Column("icon_content_type", sa.String(32)),
        sa.Column("icon_revision", sa.BigInteger()),
    )
    op.create_index("ix_plan_locations_plan_id", "plan_locations", ["plan_id"])
    op.create_index("ix_plan_locations_category_id", "plan_locations", ["category_id"])


def downgrade() -> None:
    op.drop_table("plan_locations")
    op.drop_table("plan_location_categories")
    op.drop_column("plans", "white_lists_enabled")
