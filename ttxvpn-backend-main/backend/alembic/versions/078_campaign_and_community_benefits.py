from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "078"
down_revision = "077"
branch_labels = None
depends_on = None


_NONE_BONUS = '[{"type":"none"}]'


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("label", sa.String(length=62), nullable=True))
    op.add_column(
        "campaigns",
        sa.Column(
            "bonuses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.literal_column("'[{\"type\":\"none\"}]'::jsonb"),
            nullable=False,
        ),
    )
    op.execute("UPDATE campaigns SET label = 'legacy-' || id::text WHERE label IS NULL")
    op.alter_column("campaigns", "label", nullable=False)
    op.create_index("uq_campaigns_label_lower", "campaigns", [sa.text("lower(label)")], unique=True)

    op.add_column("users", sa.Column("registration_method", sa.String(length=16), nullable=True))
    op.add_column("external_auth_states", sa.Column("campaign_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_external_auth_states_campaign_id_campaigns",
        "external_auth_states",
        "campaigns",
        ["campaign_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("telegram_login_codes", sa.Column("campaign_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_telegram_login_codes_campaign_id_campaigns",
        "telegram_login_codes",
        "campaigns",
        ["campaign_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "telegram_community_discount_settings",
        sa.Column(
            "benefits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.literal_column("'{\"discount_enabled\":true,\"free_subscription\":null}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_table(
        "telegram_community_free_subscription_claims",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "campaign_attributions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("campaign_id", sa.Integer(), nullable=False),
        sa.Column("registration_method", sa.String(length=16), nullable=True),
        sa.Column("bonus_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_index("ix_campaign_attributions_campaign_id", "campaign_attributions", ["campaign_id"])
    op.execute(
        "INSERT INTO campaign_attributions "
        "(user_id, campaign_id, registration_method, bonus_snapshot, created_at) "
        f"SELECT id, campaign_id, registration_method, '{_NONE_BONUS}'::jsonb, created_at "
        "FROM users WHERE campaign_id IS NOT NULL"
    )

    op.create_table(
        "campaign_rewards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("campaign_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payment_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("user_id", "kind", name="uq_campaign_rewards_user_kind"),
    )
    op.create_index("ix_campaign_rewards_user_id", "campaign_rewards", ["user_id"])
    op.create_index("ix_campaign_rewards_campaign_id", "campaign_rewards", ["campaign_id"])


def downgrade() -> None:
    op.drop_index("ix_campaign_rewards_campaign_id", table_name="campaign_rewards")
    op.drop_index("ix_campaign_rewards_user_id", table_name="campaign_rewards")
    op.drop_table("campaign_rewards")
    op.drop_index("ix_campaign_attributions_campaign_id", table_name="campaign_attributions")
    op.drop_table("campaign_attributions")
    op.drop_table("telegram_community_free_subscription_claims")
    op.drop_column("telegram_community_discount_settings", "benefits")
    op.drop_constraint("fk_telegram_login_codes_campaign_id_campaigns", "telegram_login_codes", type_="foreignkey")
    op.drop_column("telegram_login_codes", "campaign_id")
    op.drop_constraint("fk_external_auth_states_campaign_id_campaigns", "external_auth_states", type_="foreignkey")
    op.drop_column("external_auth_states", "campaign_id")
    op.drop_column("users", "registration_method")
    op.drop_index("uq_campaigns_label_lower", table_name="campaigns")
    op.drop_column("campaigns", "bonuses")
    op.drop_column("campaigns", "label")
