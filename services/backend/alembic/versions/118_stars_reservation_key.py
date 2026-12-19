"""Make Stars reservation requests idempotent."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "118"
down_revision = "117"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("stars_request_key", UUID(as_uuid=True)))
    op.add_column("payments", sa.Column("stars_request_hash", sa.String(64)))
    op.create_unique_constraint("uq_payments_stars_request_key", "payments", ["stars_request_key"])


def downgrade() -> None:
    op.drop_constraint("uq_payments_stars_request_key", "payments", type_="unique")
    op.drop_column("payments", "stars_request_hash")
    op.drop_column("payments", "stars_request_key")
