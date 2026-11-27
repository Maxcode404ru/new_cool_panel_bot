from alembic import op
import sqlalchemy as sa

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("remnawave_numeric_id", sa.Integer(), nullable=True))
    op.create_unique_constraint("uq_users_remnawave_numeric_id", "users", ["remnawave_numeric_id"])

    op.create_table(
        "remnawave_nodes",
        sa.Column("uuid", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("address", sa.String(256), nullable=False),
        sa.Column("country_code", sa.String(8), nullable=False),
        sa.Column("is_connected", sa.Boolean(), nullable=False),
        sa.Column("is_disabled", sa.Boolean(), nullable=False),
        sa.Column("xray_version", sa.String(32), nullable=True),
        sa.Column("node_version", sa.String(32), nullable=True),
        sa.Column("users_online", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("uptime_seconds", sa.BigInteger(), nullable=True),
        sa.Column("load_avg_1m", sa.Float(), nullable=True),
        sa.Column("load_avg_5m", sa.Float(), nullable=True),
        sa.Column("load_avg_15m", sa.Float(), nullable=True),
        sa.Column("traffic_used_bytes", sa.BigInteger(), nullable=True),
        sa.Column("traffic_limit_bytes", sa.BigInteger(), nullable=True),
        sa.Column("rx_bytes_per_sec", sa.BigInteger(), nullable=True),
        sa.Column("tx_bytes_per_sec", sa.BigInteger(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "remnawave_squads",
        sa.Column("uuid", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("inbound_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "remnawave_user_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("remnawave_user_id", sa.Integer(), nullable=False),
        sa.Column("hwid", sa.String(128), nullable=False),
        sa.Column("platform", sa.String(64), nullable=True),
        sa.Column("os_version", sa.String(64), nullable=True),
        sa.Column("device_model", sa.String(128), nullable=True),
        sa.Column("user_agent", sa.String(512), nullable=True),
        sa.Column("request_ip", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_remnawave_user_devices_remnawave_user_id", "remnawave_user_devices", ["remnawave_user_id"])

    op.create_table(
        "remnawave_user_ips",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("remnawave_user_id", sa.Integer(), nullable=False),
        sa.Column("ip", sa.String(64), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_remnawave_user_ips_remnawave_user_id", "remnawave_user_ips", ["remnawave_user_id"])

    op.create_table(
        "remnawave_system_stats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("total_users", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status_counts", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("nodes_online", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("nodes_total_bytes_lifetime", sa.BigInteger(), nullable=True),
        sa.Column("online_now", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("online_last_day", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("online_last_week", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("never_online", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bandwidth_today_bytes", sa.BigInteger(), nullable=True),
        sa.Column("bandwidth_7d_bytes", sa.BigInteger(), nullable=True),
        sa.Column("bandwidth_30d_bytes", sa.BigInteger(), nullable=True),
        sa.Column("bandwidth_calendar_month_bytes", sa.BigInteger(), nullable=True),
        sa.Column("bandwidth_year_bytes", sa.BigInteger(), nullable=True),
        sa.Column("lifetime_traffic_bytes", sa.BigInteger(), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("remnawave_system_stats")
    op.drop_index("ix_remnawave_user_ips_remnawave_user_id", table_name="remnawave_user_ips")
    op.drop_table("remnawave_user_ips")
    op.drop_index("ix_remnawave_user_devices_remnawave_user_id", table_name="remnawave_user_devices")
    op.drop_table("remnawave_user_devices")
    op.drop_table("remnawave_squads")
    op.drop_table("remnawave_nodes")
    op.drop_constraint("uq_users_remnawave_numeric_id", "users", type_="unique")
    op.drop_column("users", "remnawave_numeric_id")
