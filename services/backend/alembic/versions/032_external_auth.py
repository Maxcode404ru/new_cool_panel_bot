from alembic import op
import sqlalchemy as sa

revision = "032"
down_revision = "031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "telegram_id", existing_type=sa.BigInteger(), nullable=True)
    op.add_column(
        "users",
        sa.Column("merged_into_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )

    op.add_column("external_logins", sa.Column("email", sa.String(256)))
    op.add_column("external_logins", sa.Column("email_verified", sa.Boolean()))
    op.add_column("external_logins", sa.Column("display_name", sa.String(256)))
    op.add_column("external_logins", sa.Column("avatar_url", sa.String(512)))
    op.add_column("external_logins", sa.Column("last_login_at", sa.DateTime(timezone=True)))

    op.execute("UPDATE external_logins SET provider = 'telegram' WHERE provider = 'telegram_oidc'")
    op.create_unique_constraint(
        "uq_external_logins_user_provider", "external_logins", ["user_id", "provider"]
    )

    op.create_table(
        "auth_provider_settings",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("client_id", sa.String(256)),
        sa.Column("client_secret_encrypted", sa.String(1024)),
        sa.Column("configured_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )

    op.create_table(
        "external_auth_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("state_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("pkce_verifier", sa.String(256)),
        sa.Column("nonce", sa.String(128)),
        sa.Column("initiator_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("trust_device", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("return_path", sa.String(512)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_external_auth_states_state_hash", "external_auth_states", ["state_hash"])

    op.create_table(
        "legacy_provider_identities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("legacy_subject", sa.String(128), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(256)),
        sa.Column("email_verified", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", "provider", "legacy_subject", name="uq_legacy_provider_identity"),
    )
    op.create_index("ix_legacy_provider_identities_user_id", "legacy_provider_identities", ["user_id"])

    op.create_table(
        "account_merge_challenges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("challenge_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("canonical_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("secondary_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_account_merge_challenges_challenge_hash", "account_merge_challenges", ["challenge_hash"])

    op.create_table(
        "account_merges",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("canonical_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("secondary_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("canonical_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("secondary_user_id_snapshot", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(256)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "auth_provider_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("enabled_old", sa.Boolean(), nullable=False),
        sa.Column("enabled_new", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("client_id_changed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("secret_changed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("auth_provider_audit_logs")
    op.drop_table("account_merges")
    op.drop_index("ix_account_merge_challenges_challenge_hash", table_name="account_merge_challenges")
    op.drop_table("account_merge_challenges")
    op.drop_index("ix_legacy_provider_identities_user_id", table_name="legacy_provider_identities")
    op.drop_table("legacy_provider_identities")
    op.drop_index("ix_external_auth_states_state_hash", table_name="external_auth_states")
    op.drop_table("external_auth_states")
    op.drop_table("auth_provider_settings")

    op.drop_constraint("uq_external_logins_user_provider", "external_logins", type_="unique")
    op.execute("UPDATE external_logins SET provider = 'telegram_oidc' WHERE provider = 'telegram'")
    op.drop_column("external_logins", "last_login_at")
    op.drop_column("external_logins", "avatar_url")
    op.drop_column("external_logins", "display_name")
    op.drop_column("external_logins", "email_verified")
    op.drop_column("external_logins", "email")

    op.drop_column("users", "merged_into_user_id")
    op.alter_column("users", "telegram_id", existing_type=sa.BigInteger(), nullable=False)
