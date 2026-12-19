import hashlib
import hmac
import json
from datetime import datetime, timezone
import time
from urllib.parse import urlencode

import httpx
import pytest
from sqlalchemy import select

from app.api.v1.admin_settings import AdminTurnstileSettingsUpdate, update_admin_turnstile_settings
from app.config import settings
from app.models import AdminRateLimitRule, AdminTurnstileSettings, ApplicationSecret, RateLimitCounter
from app.services.rate_limit import consume_counter, invalidate_policy_cache
from app.services.secret_encryption import SecretCategory
from app.services.secret_store import set_secret
from app.services import telegram_auth
from app.services.turnstile import (
    TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
    TURNSTILE_MODE_ALWAYS,
    TURNSTILE_MODE_DISABLED,
    TURNSTILE_SCOPE_GLOBAL,
    issue_challenge,
    issue_clearance,
    read_challenge,
)


async def _configure_turnstile(
    db,
    *,
    mode: str = "on_rate_limit",
    scope: str = "global",
    cooldown: int = 10,
    telegram_mini_app_enabled: bool = False,
):
    db.add(AdminTurnstileSettings(
        id=1,
        mode=mode,
        scope=scope,
        cooldown_minutes=cooldown,
        telegram_mini_app_enabled=telegram_mini_app_enabled,
        site_key="0x4AAAAAAAtest",
    ))
    await set_secret(
        db,
        "turnstile_secret_key",
        SecretCategory.INTEGRATIONS,
        "turnstile-test-secret",
    )
    await db.commit()


def _mini_app_headers(user, *, ip_value: str = "198.51.100.20") -> dict[str, str]:
    token = telegram_auth.create_session_token(
        user.id,
        user.telegram_id,
        [],
        client_context=TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
    )
    return {
        "Authorization": f"Bearer {token}",
        "X-Forwarded-For": ip_value,
        "X-Twentur-UI-Context": "1",
        "X-Twentur-Client-Context": TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
    }


def _webapp_init_data(telegram_id: int, bot_token: str) -> str:
    fields = {
        "auth_date": str(int(time.time())),
        "user": json.dumps(
            {"id": telegram_id, "username": "mini_user", "first_name": "Mini"},
            separators=(",", ":"),
        ),
    }
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


async def test_turnstile_settings_default_is_disabled(db):
    from app.services.turnstile import get_turnstile_settings

    snapshot = await get_turnstile_settings(db)
    assert snapshot.mode == TURNSTILE_MODE_DISABLED
    assert snapshot.status == TURNSTILE_MODE_DISABLED
    assert snapshot.cooldown_minutes == 10
    assert snapshot.telegram_mini_app_enabled is False
    assert snapshot.ready is False


async def test_admin_turnstile_settings_store_secret_without_returning_it(db, make_user):
    admin = await make_user(telegram_id=801901)
    output = await update_admin_turnstile_settings(
        AdminTurnstileSettingsUpdate(
            mode="always",
            scope="global",
            cooldown_minutes=1440,
            telegram_mini_app_enabled=True,
            site_key=" 0x4AAAAAAAsite ",
            secret_key=" turnstile-secret ",
        ),
        db=db,
        session={"user_id": admin.id},
    )

    assert output.mode == TURNSTILE_MODE_ALWAYS
    assert output.scope == TURNSTILE_SCOPE_GLOBAL
    assert output.cooldown_minutes == 1440
    assert output.telegram_mini_app_enabled is True
    assert output.site_key == "0x4AAAAAAAsite"
    assert output.secret_key_configured is True
    assert output.status == "ready"
    assert not hasattr(output, "secret_key")

    stored = await db.get(ApplicationSecret, "turnstile_secret_key")
    assert stored is not None
    assert stored.ciphertext != "turnstile-secret"


async def test_admin_turnstile_mini_app_setting_round_trips_and_preserves_omission(db, make_user):
    admin = await make_user(telegram_id=801903)

    enabled = await update_admin_turnstile_settings(
        AdminTurnstileSettingsUpdate(telegram_mini_app_enabled=True),
        db=db,
        session={"user_id": admin.id},
    )
    assert enabled.telegram_mini_app_enabled is True

    unchanged = await update_admin_turnstile_settings(
        AdminTurnstileSettingsUpdate(mode="always"),
        db=db,
        session={"user_id": admin.id},
    )
    assert unchanged.telegram_mini_app_enabled is True
    row = await db.get(AdminTurnstileSettings, 1)
    assert row is not None and row.telegram_mini_app_enabled is True


@pytest.mark.parametrize("cooldown", [0, 1441])
async def test_admin_turnstile_settings_reject_invalid_cooldown(db, make_user, cooldown):
    admin = await make_user(telegram_id=801902 + cooldown)
    with pytest.raises(Exception):
        await update_admin_turnstile_settings(
            AdminTurnstileSettingsUpdate(cooldown_minutes=cooldown),
            db=db,
            session={"user_id": admin.id},
        )


def test_challenge_and_clearance_are_bound_to_ip_user_and_scope(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "j" * 48)
    challenge = issue_challenge(
        ip_value="198.51.100.10",
        user_id=42,
        route_group="cabinet_write",
        client_type="frontend",
        scope="global",
        purpose="rate_limit",
    )
    assert read_challenge(
        challenge,
        ip_value="198.51.100.10",
        user_id=42,
        client_type="frontend",
    ) is not None
    assert read_challenge(
        challenge,
        ip_value="198.51.100.11",
        user_id=42,
        client_type="frontend",
    ) is None

    clearance, expires_at = issue_clearance(
        ip_value="198.51.100.10",
        user_id=42,
        scope="global",
        cooldown_minutes=10,
    )
    assert expires_at > int(datetime.now(timezone.utc).timestamp())
    from app.services.turnstile import clearance_is_valid

    assert clearance_is_valid(clearance, ip_value="198.51.100.10", user_id=42, scope="global")
    assert not clearance_is_valid(clearance, ip_value="198.51.100.11", user_id=42, scope="global")


async def test_public_config_and_always_gate(db, client):
    await _configure_turnstile(
        db,
        mode="always",
        scope="global",
        cooldown=10,
        telegram_mini_app_enabled=True,
    )

    config = await client.get("/api/security/turnstile/config")
    assert config.status_code == 200
    assert config.json() == {
        "enabled": True,
        "mode": "always",
        "scope": "global",
        "site_key": "0x4AAAAAAAtest",
        "telegram_mini_app_enabled": True,
    }

    blocked = await client.get("/api/version", headers={"X-Forwarded-For": "198.51.100.12"})
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "turnstile_required"
    assert blocked.json()["captcha_required"] is True
    assert blocked.json()["captcha_challenge"]


async def test_disabled_mini_app_setting_skips_always_gate_only_for_trusted_context(
    db, client, make_user, monkeypatch
):
    await _configure_turnstile(db, mode="always", scope="global", telegram_mini_app_enabled=False)
    user = await make_user(telegram_id=801904)
    headers = _mini_app_headers(user)

    allowed = await client.get("/api/version", headers=headers)
    assert allowed.status_code == 200

    no_header = {key: value for key, value in headers.items() if key != "X-Twentur-Client-Context"}
    assert (await client.get("/api/version", headers=no_header)).status_code == 403

    wrong_header = {**headers, "X-Twentur-Client-Context": "browser"}
    assert (await client.get("/api/version", headers=wrong_header)).status_code == 403

    monkeypatch.setattr(settings, "trusted_proxy_networks", "192.0.2.0/24")
    assert (await client.get("/api/version", headers=headers)).status_code == 403


async def test_enabled_mini_app_setting_keeps_always_gate(db, client, make_user):
    await _configure_turnstile(db, mode="always", scope="global", telegram_mini_app_enabled=True)
    user = await make_user(telegram_id=801905)

    response = await client.get("/api/version", headers=_mini_app_headers(user))
    assert response.status_code == 403
    assert response.json()["detail"] == "turnstile_required"


async def test_mini_app_rate_limit_still_gets_reset_challenge_when_always_gate_is_skipped(
    db, client, make_user
):
    await _configure_turnstile(db, mode="always", scope="global", telegram_mini_app_enabled=False)
    db.add(AdminRateLimitRule(
        key="public",
        enabled=True,
        identity="ip",
        window_seconds=60,
        requests=1,
        burst=0,
        client_types="both",
    ))
    await db.commit()
    invalidate_policy_cache()
    user = await make_user(telegram_id=801906)
    headers = _mini_app_headers(user, ip_value="198.51.100.21")

    assert (await client.get("/api/version", headers=headers)).status_code == 200
    response = await client.get("/api/version", headers=headers)
    assert response.status_code == 429
    assert response.json()["captcha_required"] is True
    assert response.json()["captcha_challenge"]


async def test_webapp_auth_validates_before_always_gate_and_signs_mini_app_context(
    db, client, make_user, monkeypatch
):
    await _configure_turnstile(db, mode="always", scope="global", telegram_mini_app_enabled=False)
    bot_token = "mini-app-test-bot-token"
    monkeypatch.setattr(settings, "bot_token", bot_token)
    user = await make_user(telegram_id=801907)

    invalid = await client.post(
        "/api/auth/telegram/webapp", json={"init_data": "invalid", "terms_accepted": True}
    )
    assert invalid.status_code == 401
    assert invalid.json()["detail"] == "missing hash"

    response = await client.post(
        "/api/auth/telegram/webapp",
        json={"init_data": _webapp_init_data(user.telegram_id, bot_token), "terms_accepted": True},
    )
    assert response.status_code == 200
    session = telegram_auth.decode_session_token(response.json()["access_token"])
    assert session["client_context"] == TURNSTILE_TELEGRAM_MINI_APP_CONTEXT

    regular_token = telegram_auth.create_session_token(user.id, user.telegram_id, [])
    assert "client_context" not in telegram_auth.decode_session_token(regular_token)


async def test_user_interface_scope_needs_frontend_marker_and_bot_is_exempt(db, client, internal_auth):
    await _configure_turnstile(db, mode="always", scope="user_interface")

    direct = await client.get("/api/version", headers={"X-Forwarded-For": "198.51.100.16"})
    assert direct.status_code == 200
    ui = await client.get(
        "/api/version",
        headers={
            "X-Forwarded-For": "198.51.100.16",
            "X-Twentur-UI-Context": "1",
        },
    )
    assert ui.status_code == 403
    bot = await client.get("/api/version", headers=internal_auth)
    assert bot.status_code == 200


async def test_on_rate_limit_adds_captcha_challenge_to_429(db, client):
    await _configure_turnstile(db, mode="on_rate_limit", scope="global")
    db.add(AdminRateLimitRule(
        key="public",
        enabled=True,
        identity="ip",
        window_seconds=60,
        requests=1,
        burst=0,
        client_types="both",
    ))
    await db.commit()
    invalidate_policy_cache()

    headers = {"X-Forwarded-For": "198.51.100.15"}
    assert (await client.get("/api/version", headers=headers)).status_code == 200
    response = await client.get("/api/version", headers=headers)
    assert response.status_code == 429
    assert response.json()["detail"] == "rate_limit_exceeded"
    assert response.json()["captcha_required"] is True
    assert response.json()["captcha_challenge"]


async def test_siteverify_clears_current_rate_limit_bucket_and_returns_clearance(
    db, client, monkeypatch
):
    await _configure_turnstile(db, mode="always", scope="global", cooldown=10)
    monkeypatch.setattr(settings, "allowed_origins", "https://testserver")

    ip_value = "198.51.100.13"
    now = datetime.now(timezone.utc)
    await consume_counter(db, "public", f"ip:{ip_value}", now, 60, 1)
    challenge = issue_challenge(
        ip_value=ip_value,
        user_id=None,
        route_group="public",
        client_type="frontend",
        scope="global",
        purpose="rate_limit",
    )

    real_post = httpx.AsyncClient.post

    async def fake_siteverify(self, url, **kwargs):
        if url != "https://challenges.cloudflare.com/turnstile/v0/siteverify":
            return await real_post(self, url, **kwargs)
        assert kwargs["json"]["response"] == "fresh-token"
        return httpx.Response(
            200,
            json={"success": True, "action": "ttxvpn", "hostname": "testserver"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_siteverify)
    response = await client.post(
        "/api/security/turnstile/verify",
        headers={"X-Forwarded-For": ip_value},
        json={"token": "fresh-token", "challenge": challenge},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["verified"] is True
    assert payload["cleared"] is True
    assert payload["clearance"]
    assert payload["clearance_expires_at"]

    rows = (await db.execute(select(RateLimitCounter).where(RateLimitCounter.rule_key == "public"))).scalars().all()
    assert rows == []


async def test_siteverify_rejects_invalid_provider_response_without_clearing(db, client, monkeypatch):
    await _configure_turnstile(db, mode="on_rate_limit", scope="global")
    monkeypatch.setattr(settings, "allowed_origins", "https://testserver")
    challenge = issue_challenge(
        ip_value="198.51.100.14",
        user_id=None,
        route_group="public",
        client_type="frontend",
        scope="global",
        purpose="rate_limit",
    )

    real_post = httpx.AsyncClient.post

    async def fake_siteverify(self, url, **kwargs):
        if url != "https://challenges.cloudflare.com/turnstile/v0/siteverify":
            return await real_post(self, url, **kwargs)
        return httpx.Response(
            200,
            json={"success": False, "error-codes": ["timeout-or-duplicate"]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_siteverify)
    response = await client.post(
        "/api/security/turnstile/verify",
        headers={"X-Forwarded-For": "198.51.100.14"},
        json={"token": "replayed-token", "challenge": challenge},
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "turnstile_verification_failed"}
