import base64
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings, database_url_password, is_placeholder, settings
from app.services.secret_encryption import ALL_SECRET_CATEGORIES
from scripts import preflight


def _key(byte: int) -> str:
    return base64.b64encode(bytes([byte]) * 32).decode()


def _configure_valid(monkeypatch) -> None:
    for index, category in enumerate(ALL_SECRET_CATEGORIES, start=1):
        monkeypatch.setattr(settings, f"app_encryption_key_{category}", _key(index))
    monkeypatch.setattr(settings, "auth_provider_encryption_key", "")
    monkeypatch.setattr(settings, "internal_api_key", "k" * 40)
    monkeypatch.setattr(settings, "jwt_secret", "j" * 40)
    monkeypatch.setattr(settings, "tech_bot_token", "")
    monkeypatch.setattr(settings, "tech_bot_api_url", "")
    monkeypatch.setattr(settings, "telegram_api_id", "")
    monkeypatch.setattr(settings, "telegram_api_hash", "")
    monkeypatch.setattr(settings, "database_url", "postgresql+asyncpg://app:db-password@postgres:5432/app")
    monkeypatch.setattr(settings, "allowed_origins", "https://cabinet.example.com")


def test_preflight_passes_with_complete_configuration(monkeypatch, capsys):
    _configure_valid(monkeypatch)

    assert preflight.run() == 0
    assert capsys.readouterr().err == ""


def test_preflight_reports_every_bad_key_without_its_value(monkeypatch, capsys):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "app_encryption_key_payments", "")
    monkeypatch.setattr(settings, "app_encryption_key_session", "not-base64-value!")

    assert preflight.run() == 1
    output = capsys.readouterr().err
    assert "APP_ENCRYPTION_KEY_PAYMENTS" in output
    assert "APP_ENCRYPTION_KEY_SESSION" in output
    assert "not-base64-value!" not in output
    assert "before database migrations" in output


def test_legacy_auth_key_does_not_replace_the_category_key(monkeypatch):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "app_encryption_key_auth", "")
    monkeypatch.setattr(settings, "auth_provider_encryption_key", _key(9))

    assert preflight.run() == 1


def test_preflight_rejects_the_default_internal_key(monkeypatch, capsys):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "internal_api_key", "change_me")

    assert preflight.run() == 1
    assert "INTERNAL_API_KEY" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["", "change_me_jwt_secret_min_32_chars", "short-secret"])
def test_preflight_requires_a_real_jwt_secret(monkeypatch, capsys, value):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "jwt_secret", value)

    assert preflight.run() == 1
    output = capsys.readouterr().err
    assert "JWT_SECRET" in output
    assert not value or value not in output


@pytest.mark.parametrize("value", ["", "not-an-origin, ,", "ftp://cabinet.example.com/data"])
def test_preflight_rejects_origins_without_absolute_frontend_http_origin(monkeypatch, capsys, value):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "allowed_origins", value)

    assert preflight.run() == 1
    assert "ALLOWED_ORIGINS" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("<REQUIRED>", True),
        (" <REQUIRED> ", True),
        ("<REQUIRED_WHEN_PITR_ENABLED>", True),
        ("", False),
        (None, False),
        ("real-value", False),
        ("<html>", False),
        ("prefix-<REQUIRED>", False),
    ],
)
def test_is_placeholder(value, expected):
    assert is_placeholder(value) is expected


@pytest.mark.parametrize(
    ("setting", "variable"),
    [
        ("internal_api_key", "INTERNAL_API_KEY"),
        ("jwt_secret", "JWT_SECRET"),
        ("allowed_origins", "ALLOWED_ORIGINS"),
        ("app_encryption_key_auth", "APP_ENCRYPTION_KEY_AUTH"),
        ("app_encryption_key_session", "APP_ENCRYPTION_KEY_SESSION"),
        ("bot_token", "BOT_TOKEN"),
        ("telegram_oidc_redirect_uri", "TELEGRAM_OIDC_REDIRECT_URI"),
    ],
)
def test_preflight_rejects_unfilled_placeholders(monkeypatch, capsys, setting, variable):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, setting, "<REQUIRED>")

    assert preflight.run() == 1
    assert variable in capsys.readouterr().err


@pytest.mark.parametrize("password", ["<REQUIRED>", ""])
def test_preflight_rejects_unfilled_database_password(monkeypatch, capsys, password):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "database_url", f"postgresql+asyncpg://app:{password}@postgres:5432/app")

    assert preflight.run() == 1
    assert "POSTGRES_PASSWORD" in capsys.readouterr().err


def test_legacy_pitr_key_placeholder_keeps_startup_compatible(monkeypatch):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "pitr_config_api_key", "<REQUIRED_WHEN_PITR_ENABLED>")

    assert preflight.run() == 0


def test_database_url_password_is_decoded():
    assert database_url_password("postgresql+asyncpg://app:p%40ss@postgres:5432/app") == "p@ss"
    assert database_url_password("postgresql+asyncpg://app@postgres:5432/app") == ""
    assert database_url_password("not a database url") == ""


@pytest.mark.parametrize("password", ["/base64+key=", "ab/cd", "?query", "#hash", "a:b"])
def test_preflight_accepts_database_passwords_with_url_characters(monkeypatch, password):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "database_url", f"postgresql+asyncpg://app:{password}@postgres:5432/app")

    assert database_url_password(settings.database_url) == password
    assert preflight.run() == 0


def test_container_checks_configuration_before_migrations():
    backend_root = Path(__file__).resolve().parents[1]
    dockerfile = (backend_root / "Dockerfile").read_text()
    startup = (backend_root / "scripts" / "start.sh").read_text()

    assert "/app/scripts/start.sh" in dockerfile
    assert startup.index("scripts.preflight") < startup.index("alembic upgrade head")


def test_container_keep_alive_default_matches_settings(monkeypatch):
    startup = (Path(__file__).resolve().parents[1] / "scripts" / "start.sh").read_text()
    monkeypatch.delenv("BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS", raising=False)
    default = Settings(_env_file=None).backend_keep_alive_timeout_seconds

    assert f'--timeout-keep-alive "${{BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS:-{default}}}"' in startup


@pytest.mark.parametrize("value", ["0", "3601", "abc"])
def test_invalid_keep_alive_timeout_is_rejected(monkeypatch, value):
    monkeypatch.setenv("BACKEND_KEEP_ALIVE_TIMEOUT_SECONDS", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_preflight_accepts_enabled_redis_with_valid_url(monkeypatch, capsys):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "redis_enabled", True)
    monkeypatch.setattr(settings, "redis_url", "redis://ttxvpn-redis:6379/0")

    assert preflight.run() == 0
    assert capsys.readouterr().err == ""


def test_preflight_rejects_enabled_redis_without_url(monkeypatch, capsys):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "redis_enabled", True)
    monkeypatch.setattr(settings, "redis_url", "")

    assert preflight.run() == 1
    output = capsys.readouterr().err
    assert "REDIS_URL" in output
    assert "REDIS_ENABLED=true" in output


@pytest.mark.parametrize("bad_url", ["<REQUIRED>", "http://not-redis"])
def test_preflight_rejects_enabled_redis_with_invalid_url(monkeypatch, capsys, bad_url):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "redis_enabled", True)
    monkeypatch.setattr(settings, "redis_url", bad_url)

    assert preflight.run() == 1
    assert "REDIS_URL" in capsys.readouterr().err


def test_preflight_ignores_redis_when_disabled(monkeypatch, capsys):
    _configure_valid(monkeypatch)
    monkeypatch.setattr(settings, "redis_enabled", False)
    monkeypatch.setattr(settings, "redis_url", "")

    assert preflight.run() == 0
