from alembic import op
import sqlalchemy as sa


revision = "111"
down_revision = "110"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "squad_locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("squad_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("country_code", sa.String(length=8), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "squad_id", "name", name="uq_squad_locations_squad_name"
        ),
    )
    op.create_index(
        "ix_squad_locations_squad_id", "squad_locations", ["squad_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_squad_locations_squad_id", table_name="squad_locations")
    op.drop_table("squad_locations")
