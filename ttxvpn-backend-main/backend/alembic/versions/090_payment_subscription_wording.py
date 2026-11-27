from alembic import op
import sqlalchemy as sa


revision = "090"
down_revision = "089"
branch_labels = None
depends_on = None

_OLD_SUBSCRIPTION_TEMPLATE_RU = "Оплата подписки аккаунта: {db_number}"
_NEW_SUBSCRIPTION_TEMPLATE_RU = "Оплата тарифа аккаунта: {db_number}"


def _replace_template(old: str, new: str) -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE payment_provider_settings "
            "SET description_subscription_ru = :new "
            "WHERE description_subscription_ru = :old "
            "AND updated_by_user_id IS NULL"
        ),
        {"old": old, "new": new},
    )


def upgrade() -> None:
    _replace_template(_OLD_SUBSCRIPTION_TEMPLATE_RU, _NEW_SUBSCRIPTION_TEMPLATE_RU)


def downgrade() -> None:
    _replace_template(_NEW_SUBSCRIPTION_TEMPLATE_RU, _OLD_SUBSCRIPTION_TEMPLATE_RU)
