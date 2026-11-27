from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
import pytest

from handlers import start
from handlers.payment import stars as stars_payment, topup as topup_payment
from middlewares.i18n import get_translations
from services import api
from services.api import ApiHttpError
from utils import helpers
from utils.emoji import e


class _Message:
    def __init__(self, text: str = "/start", language_code: str = "en-US"):
        self.text = text
        self.from_user = SimpleNamespace(
            id=777,
            username="tester",
            first_name="Test",
            last_name="User",
            language_code=language_code,
        )
        self.answer = AsyncMock()
        self.answer_invoice = AsyncMock()


def _reset_brand_cache(monkeypatch, now: float = 0.0):
    clock = [now]
    monkeypatch.setattr(api, "_branding_name_cache", None)
    monkeypatch.setattr(api, "_branding_public_origin_cache", None)
    monkeypatch.setattr(api, "_branding_name_cached_at", 0.0)
    monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    return clock


def _patch_first_time_start(monkeypatch, lang: str):
    initial_user = {
        "telegram_id": 777,
        "is_banned": False,
        "language_selected": False,
        "language_code": None,
        "terms_accepted_at": "2026-01-01T00:00:00Z",
    }

    async def register_user(**_kwargs):
        return dict(initial_user)

    async def set_language(_telegram_id, language_code):
        return {
            **initial_user,
            "language_selected": True,
            "language_code": language_code,
        }

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(start.api, "register_user", register_user)
    monkeypatch.setattr(start.api, "set_language", set_language)
    monkeypatch.setattr(start, "_needs_terms", lambda _user: False)
    monkeypatch.setattr(start, "remember_language", lambda *_args: None)
    monkeypatch.setattr(start, "main_reply_keyboard", lambda _translations: None)
    monkeypatch.setattr(start, "show_profile", noop)
    monkeypatch.setattr(start, "show_start_community_offer", noop)
    language_code = "ru-RU" if lang == "ru" else "en-US"
    return _Message(language_code=language_code)


async def test_branding_cache_refreshes_at_sixty_seconds(monkeypatch):
    clock = _reset_brand_cache(monkeypatch)
    current_name = ["NexVPN"]
    current_origin = ["https://cabinet.example.com"]
    calls = []

    async def get(path):
        calls.append(path)
        return {"name": current_name[0], "public_origin": current_origin[0]}

    monkeypatch.setattr(api, "_get", get)

    assert await api.get_branding_name() == "NexVPN"
    assert api.get_cached_public_origin() == "https://cabinet.example.com"
    current_name[0] = "Northstar"
    current_origin[0] = "https://northstar.example.com"
    clock[0] = 59.999
    assert await api.get_branding_name() == "NexVPN"
    assert api.get_cached_public_origin() == "https://cabinet.example.com"
    assert calls == ["/api/branding"]

    clock[0] = 60.0
    assert await api.get_branding_name() == "Northstar"
    assert api.get_cached_public_origin() == "https://northstar.example.com"
    assert calls == ["/api/branding", "/api/branding"]


@pytest.mark.parametrize(
    "origin",
    [
        "http://cabinet.example.com",
        "https://user:password@cabinet.example.com",
        "https://cabinet.example.com/path",
        "https://cabinet.example.com?next=/profile",
        "https://cabinet.example.com#profile",
        "https://cabinet.example.com:",
        "not-a-url",
    ],
)
async def test_invalid_backend_public_origin_is_ignored(monkeypatch, origin):
    _reset_brand_cache(monkeypatch)

    async def get(_path):
        return {"name": "NexVPN", "public_origin": origin}

    monkeypatch.setattr(api, "_get", get)

    assert await api.get_branding_name() == "NexVPN"
    assert api.get_cached_public_origin() is None


async def test_legacy_branding_response_keeps_web_app_url_fallback(monkeypatch):
    _reset_brand_cache(monkeypatch)

    async def get(_path):
        return {"name": "NexVPN"}

    monkeypatch.setattr(api, "_get", get)

    assert await api.get_branding_name() == "NexVPN"
    assert api.get_cached_public_origin() is None


async def test_startup_branding_refresh_caches_public_origin(monkeypatch):
    _reset_brand_cache(monkeypatch)

    async def get(_path):
        return {"name": "NexVPN", "public_origin": "https://cabinet.example.com"}

    monkeypatch.setattr(api, "_get", get)
    from main import _refresh_public_branding

    await _refresh_public_branding()

    assert api.get_cached_public_origin() == "https://cabinet.example.com"


async def test_branding_refresh_failure_returns_last_success_without_extending_ttl(monkeypatch):
    clock = _reset_brand_cache(monkeypatch, now=60.0)
    monkeypatch.setattr(api, "_branding_name_cache", "Saved Brand")
    monkeypatch.setattr(api, "_branding_public_origin_cache", "https://saved.example.com")
    calls = []

    async def unavailable(path):
        calls.append(path)
        raise aiohttp.ClientConnectionError("backend unavailable")

    monkeypatch.setattr(api, "_get", unavailable)

    assert await api.get_branding_name() == "Saved Brand"
    assert api.get_cached_public_origin() == "https://saved.example.com"
    assert api._branding_name_cached_at == 0.0
    assert await api.get_branding_name() == "Saved Brand"
    assert calls == ["/api/branding", "/api/branding"]


async def test_cold_branding_cache_propagates_backend_unavailable(monkeypatch):
    _reset_brand_cache(monkeypatch, now=60.0)

    async def unavailable(_path):
        raise ApiHttpError(503, "/api/branding", "service_unavailable")

    monkeypatch.setattr(api, "_get", unavailable)

    with pytest.raises(ApiHttpError) as raised:
        await api.get_branding_name()

    translations = get_translations("en")
    assert helpers.error_text(translations, exc=raised.value) == (
        translations["error_backend_unavailable"].format(e_warn=e("warning"))
    )


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_new_user_welcome_uses_backend_name(monkeypatch, lang):
    message = _patch_first_time_start(monkeypatch, lang)

    async def get_branding_name():
        return "Nex <VPN>"

    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)

    await start.cmd_start(message, {})

    welcome = message.answer.await_args_list[0].args[0]
    assert "Nex &lt;VPN&gt;" in welcome
    assert "TWENTUR VPN" not in welcome
    assert len(message.answer.await_args_list) == 1


async def test_new_user_without_brand_does_not_send_hardcoded_welcome(monkeypatch):
    message = _patch_first_time_start(monkeypatch, "en")
    unavailable = ApiHttpError(503, "/api/branding", "service_unavailable")

    async def get_branding_name():
        raise unavailable

    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)

    await start.cmd_start(message, {})

    response = message.answer.await_args_list[0].args[0]
    assert response == helpers.error_text(get_translations("en"), exc=unavailable)
    assert "TWENTUR VPN" not in response
    assert len(message.answer.await_args_list) == 1


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_new_user_accepting_terms_gets_branded_welcome(monkeypatch, lang):
    message = _patch_first_time_start(monkeypatch, lang)
    monkeypatch.setattr(start, "_needs_terms", lambda _user: True)
    user = {
        "telegram_id": 777,
        "first_name": "Test",
        "last_name": "User",
        "language_selected": True,
        "language_code": lang,
    }
    accepted = AsyncMock(return_value=user)
    monkeypatch.setattr(start.api, "accept_terms", accepted)

    async def get_branding_name():
        return "Nex <VPN>"

    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)

    await start.cmd_start(message, {})

    terms_markup = message.answer.await_args.kwargs["reply_markup"]
    assert terms_markup.inline_keyboard[0][0].callback_data == "terms:accept:new"
    accepted.assert_not_awaited()

    callback_message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    call = SimpleNamespace(
        data="terms:accept:new",
        from_user=message.from_user,
        message=callback_message,
        answer=AsyncMock(),
    )
    await start.cb_accept_terms(call, get_translations(lang))

    accepted.assert_awaited_once_with(777)
    welcome = callback_message.answer.await_args.args[0]
    assert "Nex &lt;VPN&gt;" in welcome
    assert "TWENTUR VPN" not in welcome
    assert callback_message.edit_text.await_count == 1


async def test_legacy_terms_accept_callback_keeps_returning_welcome(monkeypatch):
    user = {
        "telegram_id": 777,
        "first_name": "Test",
        "last_name": "User",
        "language_selected": True,
        "language_code": "en",
    }
    monkeypatch.setattr(start.api, "accept_terms", AsyncMock(return_value=user))
    get_branding_name = AsyncMock(side_effect=AssertionError("legacy callback must not fetch brand"))
    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)
    monkeypatch.setattr(start, "main_reply_keyboard", lambda _translations: None)
    monkeypatch.setattr(start, "show_profile", AsyncMock())
    monkeypatch.setattr(start, "show_start_community_offer", AsyncMock())
    message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    call = SimpleNamespace(
        data="terms:accept",
        from_user=SimpleNamespace(id=777),
        message=message,
        answer=AsyncMock(),
    )

    await start.cb_accept_terms(call, get_translations("en"))

    get_branding_name.assert_not_awaited()
    assert message.answer.await_args.args[0] == "🖤 Welcome back, Test User!"


async def test_new_user_terms_acceptance_waits_for_branding_api(monkeypatch):
    unavailable = ApiHttpError(503, "/api/branding", "service_unavailable")
    accepted = AsyncMock()
    monkeypatch.setattr(start.api, "accept_terms", accepted)
    monkeypatch.setattr(
        start.api, "get_branding_name", AsyncMock(side_effect=unavailable),
    )
    message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    call = SimpleNamespace(
        data="terms:accept:new",
        from_user=SimpleNamespace(id=777),
        message=message,
        answer=AsyncMock(),
    )

    await start.cb_accept_terms(call, get_translations("en"))

    accepted.assert_not_awaited()
    assert message.edit_text.await_count == 0
    assert message.answer.await_args.args[0] == helpers.error_text(
        get_translations("en"), exc=unavailable,
    )
    call.answer.assert_awaited_once()


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_start_deeplink_topup_invoice_uses_backend_name(monkeypatch, lang):
    t = get_translations(lang)
    name = "NexVPN"
    message = _Message()

    async def get_branding_name():
        return name

    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)
    monkeypatch.setattr(start.pm, "stars_rate_to_rub", lambda _methods: 2.0)
    monkeypatch.setattr(start, "settings", SimpleNamespace(stars_min_amount=1))

    await start._send_topup_stars_invoice(message, 250, [], t)

    title = message.answer_invoice.await_args.kwargs["title"]
    assert title == t["topup_stars_title"].format(brand=name)
    assert len(title) <= helpers.TELEGRAM_INVOICE_TITLE_MAX_LENGTH


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_subscription_deeplink_invoice_uses_backend_name(monkeypatch, lang):
    t = get_translations(lang)
    name = "NexVPN"
    plan_label = "Премиум" if lang == "ru" else "Premium"
    plan = {
        "id": 42,
        "name": "premium",
        "display_name": plan_label,
        "plan_type": "periodic",
        "periods": [{"id": 8, "duration_days": 30}],
        "traffic_limit_bytes": None,
    }
    message = _Message()

    async def get_plans(_lang, _telegram_id):
        return [plan]

    async def quote_subscription(*_args):
        return {"total": "120.00", "plan_price": "120.00", "promo_code": None}

    async def get_branding_name():
        return name

    monkeypatch.setattr(start.api, "get_plans", get_plans)
    monkeypatch.setattr(start.api, "quote_subscription", quote_subscription)
    monkeypatch.setattr(start.api, "get_branding_name", get_branding_name)
    monkeypatch.setattr(start.pm, "stars_rate_to_rub", lambda _methods: 2.0)
    monkeypatch.setattr(start, "settings", SimpleNamespace(stars_min_amount=1))

    await start._send_subscription_stars_invoice(message, 42, 8, [], t, lang)

    title = message.answer_invoice.await_args.kwargs["title"]
    assert title == f"{name} — {plan_label}"
    assert len(title) <= helpers.TELEGRAM_INVOICE_TITLE_MAX_LENGTH


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_stars_subscription_callback_uses_backend_name(monkeypatch, lang):
    t = get_translations(lang)
    name = "NexVPN"
    plan_label = "Премиум" if lang == "ru" else "Premium"
    plan = {
        "id": 42,
        "name": "premium",
        "display_name": plan_label,
        "plan_type": "periodic",
        "duration_days": 30,
        "traffic_limit_bytes": None,
    }
    message = SimpleNamespace(edit_text=AsyncMock(), answer_invoice=AsyncMock())
    call = SimpleNamespace(
        data="pay:stars:42",
        from_user=SimpleNamespace(id=777),
        message=message,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(get_data=AsyncMock(return_value={}))

    async def allow_user(*_args, **_kwargs):
        return {"telegram_id": 777}

    async def allow_guard(*_args, **_kwargs):
        return True

    async def get_payment_methods():
        return [{"provider": "stars"}]

    async def get_plan(_state, _plan_id):
        return plan

    async def no_selected_period(_state, _plan):
        return None

    async def quote_subscription(*_args):
        return {"total": "120.00", "plan_price": "120.00", "promo_code": None}

    async def get_branding_name():
        return name

    monkeypatch.setattr(stars_payment, "get_user_or_error", allow_user)
    monkeypatch.setattr(stars_payment, "maintenance_guard", allow_guard)
    monkeypatch.setattr(stars_payment.api, "get_payment_methods", get_payment_methods)
    monkeypatch.setattr(stars_payment.pm, "stars_enabled", lambda _methods: True)
    monkeypatch.setattr(stars_payment.pm, "stars_rate_to_rub", lambda _methods: 2.0)
    monkeypatch.setattr(stars_payment, "get_cached_plan", get_plan)
    monkeypatch.setattr(stars_payment, "_resolve_selected_period", no_selected_period)
    monkeypatch.setattr(stars_payment.api, "quote_subscription", quote_subscription)
    monkeypatch.setattr(stars_payment.api, "get_branding_name", get_branding_name)
    monkeypatch.setattr(stars_payment, "back_keyboard", lambda *_args: None)
    monkeypatch.setattr(stars_payment, "settings", SimpleNamespace(stars_min_amount=1))

    await stars_payment.cb_pay_stars(call, state, t, lang)

    title = message.answer_invoice.await_args.kwargs["title"]
    assert title == f"{name} — {plan_label}"
    assert len(title) <= helpers.TELEGRAM_INVOICE_TITLE_MAX_LENGTH


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_regular_topup_invoice_uses_backend_name(monkeypatch, lang):
    t = get_translations(lang)
    name = "NexVPN"
    message = _Message()

    async def get_branding_name():
        return name

    monkeypatch.setattr(topup_payment.api, "get_branding_name", get_branding_name)
    monkeypatch.setattr(topup_payment.pm, "stars_rate_to_rub", lambda _methods: 2.0)
    monkeypatch.setattr(topup_payment, "settings", SimpleNamespace(stars_min_amount=1))

    await topup_payment._create_topup_invoice(
        message, t, 777, "stars", "stars", "Stars", 250, [],
    )

    title = message.answer_invoice.await_args.kwargs["title"]
    assert title == t["topup_stars_title"].format(brand=name)
    assert len(title) <= helpers.TELEGRAM_INVOICE_TITLE_MAX_LENGTH


async def test_regular_topup_without_brand_does_not_send_invoice(monkeypatch):
    message = _Message()
    unavailable = ApiHttpError(503, "/api/branding", "service_unavailable")

    async def get_branding_name():
        raise unavailable

    monkeypatch.setattr(topup_payment.api, "get_branding_name", get_branding_name)

    await topup_payment._create_topup_invoice(
        message, get_translations("en"), 777, "stars", "stars", "Stars", 250, [],
    )

    assert message.answer_invoice.await_count == 0
    assert message.answer.await_args.args[0] == helpers.error_text(
        get_translations("en"), exc=unavailable,
    )


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_stars_titles_with_long_names_stay_within_telegram_limit(lang):
    t = get_translations(lang)

    titles = (
        helpers.stars_invoice_title(t["payment_stars_title"], "B" * 80, "P" * 80),
        helpers.stars_invoice_title(t["topup_stars_title"], "B" * 80),
    )

    assert all(1 <= len(title) <= helpers.TELEGRAM_INVOICE_TITLE_MAX_LENGTH for title in titles)
