import re
from urllib.parse import urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.version import APP_VERSION

_PLACEHOLDER_PATTERN = re.compile(r"<[A-Z0-9_]+>")


def is_placeholder(value: str | None) -> bool:
    return bool(value) and _PLACEHOLDER_PATTERN.fullmatch(value.strip()) is not None


def database_url_password(url: str) -> str:
    try:
        password = make_url(url).password
    except (ArgumentError, ValueError):
        return ""
    return str(password or "")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def app_version(self) -> str:
        """Installed code version; never read from the environment."""
        return APP_VERSION

    # ─── Database ────────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://ttxvpn:password@postgres:5432/ttxvpn"
    db_pool_size: int = 10
    db_max_overflow: int = 30
    db_pool_timeout_seconds: float = 60.0
    db_pool_recycle_seconds: int = 600
    worker_lock_pool_size: int = Field(default=8, ge=2, le=32)
    backend_workers: int = 1
    backend_keep_alive_timeout_seconds: int = Field(default=75, ge=1, le=3600)

    # ─── Graceful shutdown ───────────────────────────────────────────────────
    shutdown_drain_seconds: float = 10.0
    shutdown_graceful_timeout: float = 60.0

    # ─── Backend ─────────────────────────────────────────────────────────────
    internal_api_key: str = "change_me"
    allowed_origins: str = "https://vpn.twentur.com"
    oauth_redirect_base_url: str = ""

    cloudflare_proxy_enabled: bool = False
    cloudflare_proxy_networks: str = ""
    trusted_proxy_networks: str = "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,::1/128,fc00::/7"

    # ─── Rate limiting ───────────────────────────────────────────────────────
    rate_limit_shared_ip_users: int = 64

    # ─── Redis (auxiliary ephemeral store) ──────────────────────────────────
    redis_enabled: bool = False
    redis_url: str = ""

    # ─── GitHub release tracking ─────────────────────────────────────────────
    github_api_token: str = ""

    # ─── Runtime secret encryption ──────────────────────────────────────────
    app_encryption_key_auth: str = ""
    app_encryption_key_telegram: str = ""
    app_encryption_key_payments: str = ""
    app_encryption_key_storage: str = ""
    app_encryption_key_integrations: str = ""
    app_encryption_key_session: str = ""
    auth_provider_encryption_key: str = ""

    # ─── Remnawave ───────────────────────────────────────────────────────────
    remnawave_url: str = ""
    remnawave_api_key: str = ""

    remnawave_health_check_interval: int = 60
    remnawave_connect_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    remnawave_read_timeout_seconds: float = Field(default=8.0, gt=0, le=120)
    remnawave_write_timeout_seconds: float = Field(default=5.0, gt=0, le=120)
    remnawave_pool_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    remnawave_max_retries: int = Field(default=2, ge=0, le=3)
    remnawave_retry_base_delay_seconds: float = Field(default=0.25, ge=0, le=10)
    remnawave_retry_max_delay_seconds: float = Field(default=5.0, gt=0, le=60)
    remnawave_devices_cache_ttl_seconds: int = Field(default=10, ge=0, le=300)
    remnawave_devices_stale_ttl_seconds: int = Field(default=300, ge=0, le=3600)
    remnawave_devices_cache_max_entries: int = Field(default=2048, ge=0, le=10000)

    # ─── Remnawave sync ──────────────────────────────────────────────────────
    stats_sync_interval_minutes: int = 240

    # ─── PITR ────────────────────────────────────────────────────────────────
    pitr_enabled: bool = False
    pitr_archive_timeout_seconds: int = 60
    pitr_config_api_key: str = ""

    # ─── Plan configuration sync ─────────────────────────────────────────────
    plan_sync_interval_seconds: int = 60
    plan_sync_batch_size: int = 100
    plan_sync_max_attempts: int = 3
    plan_sync_retry_delay_seconds: int = 60

    # ─── Remnawave profile cleanup (account merge) ───────────────────────────
    remnawave_profile_cleanup_interval_seconds: int = Field(default=30, ge=1, le=3600)
    remnawave_profile_cleanup_batch_size: int = Field(default=20, ge=1, le=200)
    remnawave_profile_cleanup_max_attempts: int = Field(default=6, ge=1, le=50)
    remnawave_profile_cleanup_retry_base_seconds: int = Field(default=60, ge=0, le=3600)
    remnawave_profile_cleanup_retry_max_seconds: int = Field(default=3600, ge=1, le=86400)

    # ─── Remnawave node sync ─────────────────────────────────────────────────
    remnawave_node_sync_enabled: bool = True
    remnawave_node_sync_interval_seconds: int = 3600

    # ─── Remnawave session sync ──────────────────────────────────────────────
    remnawave_session_sync_enabled: bool = False
    remnawave_ip_job_poll_timeout_seconds: int = 60
    remnawave_session_sync_concurrency: int = Field(default=4, ge=1, le=32)

    # ─── Subscription abuse detection ────────────────────────────────────────
    abuse_check_enabled: bool = True
    abuse_ip_window_minutes: int = Field(default=90, ge=5, le=1440)
    abuse_refresh_ip_cache: bool = True

    # ─── Telegram bots ───────────────────────────────────────────────────────
    bot_token: str = ""
    tech_bot_token: str = ""
    tech_bot_api_url: str = ""
    telegram_api_id: str = ""
    telegram_api_hash: str = ""

    # ─── Telegram Stars ──────────────────────────────────────────────────────
    stars_to_rub_rate: float = 1.0

    # ─── Payment webhooks ────────────────────────────────────────────────────
    payment_webhook_base_url: str = "https://payment.example.com"

    # ─── Heleket ───────────────────────────────────────────────────────────────
    heleket_merchant_id: str = ""
    heleket_api_key: str = ""
    heleket_webhook_path: str = "/api/heleket"

    # ─── Platega ───────────────────────────────────────────────────────────────
    platega_merchant_id: str = ""
    platega_api_key: str = ""
    platega_webhook_path: str = "/api/platega"

    platega_description_subscription: str = "Оплата тарифа аккаунта: {db_number}"
    platega_description_topup: str = "Пополнения баланса аккаунта: {db_number}"

    # ─── Telegram notifications ──────────────────────────────────────────────
    notification_chat: str = ""
    error_chat: str = ""
    error_report_interval_minutes: int = 5
    notify_timezone: str = "Europe/Moscow"

    reports_daily_chat: str = ""
    reports_weekly_chat: str = ""
    reports_monthly_chat: str = ""
    violations_chat: str = ""
    tickets_chat: str = ""

    # ─── Support tickets ────────────────────────────────────────────────────────
    ticket_image_max_mb: int = 10

    # ─── Broadcast media ─────────────────────────────────────────────────────
    broadcast_gif_max_mb: int = 15
    broadcast_video_max_mb: int = 50

    # ─── Payment hang-checker ────────────────────────────────────────────────
    payment_check_interval_minutes: int = 10
    payment_check_max_hours: int = 24
    payment_check_cooldown_seconds: int = 60

    # ─── Payment limits ──────────────────────────────────────────────────────
    payment_recreate_cooldown_seconds: int = 60

    balance_topup_max_amount: int = 1_000_000

    # ─── Referral program ──────────────────────────────────────────────────────
    referral_cashback_percent: float = 10.0
    referral_bonus_min_topup: int = 100
    referral_referrer_bonus: int = 30
    referral_referred_bonus: int = 30

    # ─── Cabinet auth (Telegram OIDC) ───────────────────────────────────────────
    owner_id: str = ""
    telegram_oidc_state_ttl_seconds: int = 600
    jwt_secret: str = "change_me_jwt_secret_min_32_chars"
    jwt_expire_hours: int = 168

    # ─── Telegram bot-based fallback login ───────────────────────────────────
    telegram_login_code_ttl_seconds: int = 600

    # ─── Bedolaga backup migration ──────────────────────────────────────────────
    migration_upload_max_mb: int = 100
    autopay_check_interval_minutes: int = 15

    # ─── Admin dashboard ────────────────────────────────────────────────────────
    bot_heartbeat_interval_seconds: int = 30

    # ─── Bot-blocked detection ──────────────────────────────────────────────────
    bot_blocked_check_enabled: bool = True
    bot_blocked_check_time: str = "06:00"
    bot_blocked_check_batch_size: int = 25
    bot_blocked_check_batch_delay_seconds: float = 1.0

    # ─── Archived plans ──────────────────────────────────────────────────────────
    archived_plan_downgrade_check_enabled: bool = True
    archived_plan_downgrade_check_time: str = "05:00"

    # ─── USD/RUB exchange rate ──────────────────────────────────────────────────
    exchange_rate_sync_enabled: bool = True
    exchange_rate_sync_time: str = "23:00"

    # ─── Log rotation ──────────────────────────────────────────────────────────
    log_rotation_enabled: bool = False
    log_rotation_time: str = "midnight"
    log_rotation_keep_days: int = 7
    log_rotation_compress: bool = True
    log_rotation_send_telegram: bool = False
    log_rotation_chat_id: str = ""
    log_dir: str = "logs"
    log_info_file: str = "info.log"
    log_warning_file: str = "warning.log"
    log_error_file: str = "error.log"
    log_payment_file: str = "payment.log"
    log_frontend_file: str = "frontend.log"
    log_bot_file: str = "bot.log"

    # ─── Backup ────────────────────────────────────────────────────────────────
    database_backup_enabled: bool = False
    database_backup_time: str = "03:00"
    database_backup_keep_days: int = 7
    database_backup_compress: bool = True
    database_backup_send_telegram: bool = False
    database_backup_chat_id: str = ""
    database_backup_dir: str = "backup/database"
    log_backup_dir: str = "backup/log"
    database_backup_password: str = ""

    # ─── S3 backup ─────────────────────────────────────────────────────────────
    s3_backup_enabled: bool = False
    s3_backup_url: str = ""
    s3_backup_bucket: str = ""
    s3_backup_bucket_dir: str = "ttxvpn-backup"
    s3_backup_access: str = ""
    s3_backup_secret: str = ""
    s3_backup_region: str = "us-east-1"

    def get_allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def get_public_site_origin(self) -> str:
        for raw_origin in self.get_allowed_origins():
            try:
                parsed = urlsplit(raw_origin)
                parsed.port
            except ValueError:
                continue
            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                continue
            return f"{parsed.scheme.lower()}://{parsed.netloc}"

        raise RuntimeError(
            "ALLOWED_ORIGINS must contain an absolute HTTP(S) frontend origin "
            "for public links"
        )

    def get_public_https_origin(self) -> str | None:
        for raw_origin in self.get_allowed_origins():
            try:
                parsed = urlsplit(raw_origin)
                port = parsed.port
            except ValueError:
                continue
            if (
                parsed.scheme.lower() != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or port == 0
                or parsed.netloc.endswith(":")
                or "\\" in raw_origin
                or any(char.isspace() for char in raw_origin)
            ):
                continue
            return f"https://{parsed.netloc}"
        return None

    def get_oauth_redirect_base_url(self) -> str:
        raw = self.oauth_redirect_base_url
        if raw.strip():
            if (
                raw != raw.strip()
                or "\\" in raw
                or any(char.isspace() for char in raw)
            ):
                raise RuntimeError(
                    "OAUTH_REDIRECT_BASE_URL must be a bare HTTP(S) origin without whitespace"
                )
            try:
                parsed = urlsplit(raw)
                port = parsed.port
            except ValueError as exc:
                raise RuntimeError(
                    "OAUTH_REDIRECT_BASE_URL must be a bare HTTP(S) origin"
                ) from exc
            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or port == 0
                or parsed.netloc.endswith(":")
            ):
                raise RuntimeError(
                    "OAUTH_REDIRECT_BASE_URL must be a bare HTTP(S) origin "
                    "without credentials, path, query or fragment"
                )
            return f"{parsed.scheme.lower()}://{parsed.netloc}"

        origin = self.get_public_https_origin()
        if origin is None:
            raise RuntimeError(
                "OAUTH_REDIRECT_BASE_URL is empty and ALLOWED_ORIGINS has no "
                "usable HTTPS frontend origin for OAuth callbacks"
            )
        return origin


settings = Settings()
