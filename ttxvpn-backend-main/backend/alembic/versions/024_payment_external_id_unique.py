from alembic import op

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_payments_provider_external_id", "payments", ["provider", "external_id"])


def downgrade() -> None:
    op.drop_constraint("uq_payments_provider_external_id", "payments", type_="unique")
