from alembic import op
import sqlalchemy as sa


revision = "058"
down_revision = "057"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_notification_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("notification_chat", sa.String(length=128), nullable=True),
        sa.Column("error_chat", sa.String(length=128), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("ticket_main_chat", sa.String(length=128), nullable=True),
        sa.Column("ticket_category_chats", sa.JSON(), nullable=False),
        sa.Column("ticket_followup_delay_minutes", sa.Integer(), nullable=False),
        sa.Column("ticket_sla_enabled", sa.Boolean(), nullable=False),
        sa.Column("ticket_sla_hours", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "admin_update_repositories",
        sa.Column("service", sa.String(length=16), primary_key=True),
        sa.Column("repository", sa.String(length=256), nullable=False),
        sa.Column("branch", sa.String(length=256), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("check_interval_hours", sa.Integer(), nullable=False),
        sa.Column("current_version", sa.String(length=64), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_release_tag", sa.String(length=128), nullable=True),
        sa.Column("last_release_url", sa.String(length=512), nullable=True),
        sa.Column("latest_release_tag", sa.String(length=128), nullable=True),
        sa.Column("latest_release_url", sa.String(length=512), nullable=True),
        sa.Column("update_available", sa.Boolean(), nullable=False),
        sa.Column("update_command", sa.String(length=512), nullable=True),
        sa.Column("last_error", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "admin_maintenance_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("message_ru", sa.Text(), nullable=False),
        sa.Column("message_en", sa.Text(), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "admin_information_visibility",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("news", sa.Boolean(), nullable=False),
        sa.Column("faq", sa.Boolean(), nullable=False),
        sa.Column("documents", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "admin_rate_limit_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("global_window_seconds", sa.Integer(), nullable=False),
        sa.Column("global_requests", sa.Integer(), nullable=False),
        sa.Column("global_burst", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    op.create_table(
        "admin_rate_limit_rules",
        sa.Column("key", sa.String(length=32), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("identity", sa.String(length=16), nullable=False),
        sa.Column("window_seconds", sa.Integer(), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("burst", sa.Integer(), nullable=False),
        sa.Column("client_types", sa.String(length=16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "rate_limit_counters",
        sa.Column("rule_key", sa.String(length=32), primary_key=True),
        sa.Column("identity_hash", sa.String(length=64), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "ticket_notification_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_message_id", sa.Integer(), sa.ForeignKey("support_ticket_messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("dedupe_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.String(length=256), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("dedupe_key", name="uq_ticket_notification_delivery_dedupe"),
    )
    op.create_index(
        "ix_ticket_notification_deliveries_due",
        "ticket_notification_deliveries",
        ["status", "next_attempt_at"],
    )

    op.create_table(
        "update_release_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("service", sa.String(length=16), nullable=False),
        sa.Column("release_tag", sa.String(length=128), nullable=False),
        sa.Column("release_url", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.String(length=256), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("service", "release_tag", name="uq_update_release_notification"),
    )
    op.create_index(
        "ix_update_release_notifications_due",
        "update_release_notifications",
        ["status", "next_attempt_at"],
    )

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO admin_rate_limit_settings "
            "(id, enabled, global_window_seconds, global_requests, global_burst) "
            "VALUES (1, true, 60, 120, 30)"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO admin_rate_limit_rules "
            "(key, enabled, identity, window_seconds, requests, burst, client_types) VALUES "
            "('public', true, 'ip', 60, 60, 15, 'both'), "
            "('auth', true, 'ip', 60, 20, 5, 'both'), "
            "('telegram_login', true, 'ip', 600, 5, 2, 'frontend'), "
            "('cabinet_read', true, 'user', 60, 180, 30, 'frontend'), "
            "('cabinet_write', true, 'user', 60, 60, 15, 'frontend'), "
            "('payments', true, 'user', 3600, 10, 3, 'both'), "
            "('promotions', true, 'user_and_ip', 60, 5, 2, 'both'), "
            "('referrals', true, 'user', 3600, 3, 1, 'both'), "
            "('support', true, 'user', 60, 20, 5, 'both'), "
            "('admin', true, 'user', 60, 240, 40, 'frontend'), "
            "('sse', true, 'user', 60, 12, 4, 'both')"
        )
    )
    conn.execute(
        sa.text(
            "INSERT INTO admin_update_repositories "
            "(service, repository, branch, enabled, check_interval_hours, update_available) VALUES "
            "('frontend', 'MXLXTXFF/ttxvpn-frontend', 'main', true, 24, false), "
            "('backend', 'MXLXTXFF/ttxvpn-backend', 'main', true, 24, false), "
            "('bot', 'MXLXTXFF/ttxvpn-bot', 'main', true, 24, false)"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_update_release_notifications_due", table_name="update_release_notifications")
    op.drop_table("update_release_notifications")
    op.drop_index("ix_ticket_notification_deliveries_due", table_name="ticket_notification_deliveries")
    op.drop_table("ticket_notification_deliveries")
    op.drop_table("rate_limit_counters")
    op.drop_table("admin_rate_limit_rules")
    op.drop_table("admin_rate_limit_settings")
    op.drop_table("admin_information_visibility")
    op.drop_table("admin_maintenance_settings")
    op.drop_table("admin_update_repositories")
    op.drop_table("admin_notification_settings")
