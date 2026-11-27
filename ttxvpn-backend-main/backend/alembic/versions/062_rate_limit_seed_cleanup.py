from alembic import op
import sqlalchemy as sa


revision = "062"
down_revision = "061"
branch_labels = None
depends_on = None


_SEEDED_RULES = (
    ("public", "ip", 60, 60, 15, "both"),
    ("auth", "ip", 60, 20, 5, "both"),
    ("telegram_login", "ip", 600, 5, 2, "frontend"),
    ("cabinet_read", "user", 60, 180, 30, "frontend"),
    ("cabinet_write", "user", 60, 60, 15, "frontend"),
    ("payments", "user", 3600, 10, 3, "both"),
    ("promotions", "user_and_ip", 60, 5, 2, "both"),
    ("referrals", "user", 3600, 3, 1, "both"),
    ("support", "user", 60, 20, 5, "both"),
    ("admin", "user", 60, 240, 40, "frontend"),
    ("sse", "user", 60, 12, 4, "both"),
)


def upgrade() -> None:
    conn = op.get_bind()
    for key, identity, window_seconds, requests, burst, client_types in _SEEDED_RULES:
        conn.execute(
            sa.text(
                "DELETE FROM admin_rate_limit_rules "
                "WHERE key = :key AND enabled AND identity = :identity "
                "AND window_seconds = :window_seconds AND requests = :requests "
                "AND burst = :burst AND client_types = :client_types"
            ),
            {
                "key": key,
                "identity": identity,
                "window_seconds": window_seconds,
                "requests": requests,
                "burst": burst,
                "client_types": client_types,
            },
        )


def downgrade() -> None:
    pass
