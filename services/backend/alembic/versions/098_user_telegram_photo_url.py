"""Add users.photo_url for the Telegram profile photo.

The column stores the photo URL received from Telegram OIDC (`picture` claim)
and MiniApp `initData` (`photo_url`), and is exposed as nullable `photo_url`
in `GET /api/me`. Existing rows start as NULL and are filled on the next
Telegram login or MiniApp auth.
"""

import sqlalchemy as sa
from alembic import op

revision = "098"
down_revision = "097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("photo_url", sa.String(512), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "photo_url")
