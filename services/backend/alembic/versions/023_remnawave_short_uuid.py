import sqlalchemy as sa
from alembic import op

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("remnawave_short_uuid", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_users_remnawave_short_uuid", "users", ["remnawave_short_uuid"])


def downgrade() -> None:
    op.drop_constraint("uq_users_remnawave_short_uuid", "users", type_="unique")
    op.drop_column("users", "remnawave_short_uuid")
