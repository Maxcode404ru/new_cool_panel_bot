from handlers.start import build_welcome_text
from utils import helpers


def test_stars_amount_rounds_up_and_respects_minimum():
    assert helpers.calc_stars(100.0, 2.0, 1) == 50
    assert helpers.calc_stars(101.0, 2.0, 1) == 51
    assert helpers.calc_stars(1.0, 2.0, 10) == 10


def test_date_formatters_handle_missing_and_malformed_values():
    assert helpers.format_date(None) == "—"
    assert helpers.format_datetime(None) == "—"
    assert helpers.format_date("2026-09-09T12:30:00Z") == "09.09.2026"
    assert helpers.format_datetime("2026-09-09T12:30:00Z") == "09.09.2026 12:30"
    assert helpers.format_date("not-a-date") == "not-a-date"


def test_traffic_label_uses_unlimited_or_gigabyte_values():
    t = {"plan_traffic_unlimited": "unlimited", "plan_traffic_gb": "{gb} GB"}
    assert helpers.plan_traffic_label({"traffic_limit_bytes": None}, t) == "unlimited"
    assert helpers.plan_traffic_label({"traffic_limit_bytes": 10 * 1024 ** 3}, t) == "10 GB"


def test_ban_message_includes_only_provided_details():
    t = {
        "error_banned": "banned",
        "error_banned_reason": "reason: {reason}",
        "error_banned_until": "until: {until}",
        "error_banned_access": "vpn off",
    }
    assert helpers.format_ban_message(t, {}) == "banned\nvpn off"
    message = helpers.format_ban_message(t, {"ban_reason": "spam", "ban_until": "2026-09-09T12:30:00Z"})
    assert message == "banned\nreason: spam\nuntil: 09.09.2026 12:30\nvpn off"


def test_ban_message_explains_that_access_is_suspended():
    """A ban now disables the Remnawave profile, so the text must say so."""
    import json
    import pathlib as _pathlib

    root = _pathlib.Path(helpers.__file__).resolve().parent.parent
    for code in ("ru", "en"):
        translations = json.loads((root / "locales" / f"{code}.json").read_text(encoding="utf-8"))
        message = helpers.format_ban_message(translations, {})
        assert translations["error_banned_access"] in message


def test_subscription_status_text_covers_active_expired_and_inactive():
    t = {
        "subscription_active": "active {expires}",
        "subscription_expired": "expired {expires}",
        "subscription_inactive": "inactive",
    }
    assert helpers.subscription_status_text({"subscription_status": "active"}, t).startswith("active")
    assert helpers.subscription_status_text({"subscription_status": "expired"}, t).startswith("expired")
    assert helpers.subscription_status_text({"subscription_status": "none"}, t) == "inactive"


def test_name_formatter_falls_back_to_localized_default():
    t = {"profile_default_name": "User"}
    assert helpers.format_name({"first_name": "Ann", "last_name": "Lee"}, t) == "Ann Lee"
    assert helpers.format_name({"first_name": "Ann"}, t) == "Ann"
    assert helpers.format_name({}, t) == "User"


def test_welcome_text_escapes_user_supplied_html():
    user = {"first_name": '<a href="https://evil.invalid">Click</a>'}
    translations = {"profile_default_name": "User", "welcome_new": "Hi {name}"}

    assert build_welcome_text(user, translations, "welcome_new") == (
        "Hi &lt;a href=&quot;https://evil.invalid&quot;&gt;Click&lt;/a&gt;"
    )
