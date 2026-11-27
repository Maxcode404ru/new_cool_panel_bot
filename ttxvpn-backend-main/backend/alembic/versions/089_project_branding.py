from alembic import op
import sqlalchemy as sa


revision = "089"
down_revision = "088"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_branding",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), server_default=sa.text("'TWENTUR VPN'"), nullable=False),
        sa.Column("logo_source_url", sa.String(length=2048), nullable=True),
        sa.Column("logo_data", sa.LargeBinary(), nullable=True),
        sa.Column("logo_revision_counter", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_project_branding_singleton"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(sa.text("INSERT INTO project_branding (id, name) VALUES (1, 'TWENTUR VPN')"))


def downgrade() -> None:
    op.drop_table("project_branding")
