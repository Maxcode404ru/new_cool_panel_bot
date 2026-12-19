from alembic import op
import sqlalchemy as sa


revision = "113"
down_revision = "112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "squad_display_order",
        sa.Column("squad_id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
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
    )
    op.create_index(
        "ix_squad_display_order_sort_order", "squad_display_order", ["sort_order"]
    )
    op.execute(
        """
        INSERT INTO squad_display_order (squad_id, name, sort_order)
        SELECT squad_id, squad_id, (row_number() OVER (ORDER BY squad_id) - 1)::integer
        FROM (SELECT DISTINCT squad_id FROM squad_locations) AS squads
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_squad_display_order_sort_order", table_name="squad_display_order"
    )
    op.drop_table("squad_display_order")
