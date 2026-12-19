from middlewares.i18n import get_translations
from handlers import menu
from utils import helpers

USER = {
    "telegram_id": 777,
    "first_name": "Ann",
    "balance": "50.00",
    "subscription_status": "active",
    "subscription_expires_at": "2026-12-09T00:00:00Z",
    "subscription_url": "https://subscription.example/abc",
    "created_at": "2026-01-01T00:00:00Z",
    "traffic_limit_bytes": 50 * 1024 ** 3,
    "traffic_used_bytes": 5 * 1024 ** 3,
    "traffic_reset_mode": "billing_cycle_monthly",
    "traffic_reset_at": "2026-12-09T08:30:00+00:00",
}


class _Message:
    def __init__(self):
        self.edits = []
        self.photos = []
        self.photo = None

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))

    async def answer_photo(self, **kwargs):
        self.photos.append(kwargs)


class _Call:
    def __init__(self):
        self.message = _Message()
        self.answers = 0

    async def answer(self, *args, **kwargs):
        self.answers += 1


class _State:
    async def clear(self):
        pass


def test_billing_cycle_reset_shows_planned_date_next_to_limit():
    t = get_translations("ru")
    block = helpers.subscription_traffic_block(USER, t)

    assert "Трафик: <b>50 ГБ</b>" in block
    assert "09.12.2026" in block
    assert "в дату оформления" in block


def test_global_monthly_reset_is_localized_in_english():
    t = get_translations("en")
    user = {**USER, "traffic_reset_mode": "global_monthly", "traffic_reset_at": "2026-12-01T00:00:00Z"}

    block = helpers.subscription_traffic_block(user, t)

    assert "Traffic: <b>50 GB</b>" in block
    assert "01.12.2026" in block
    assert "on the 1st of the month" in block


def test_null_reset_fields_hide_only_the_date():
    t = get_translations("ru")
    user = {**USER, "traffic_reset_mode": None, "traffic_reset_at": None}

    block = helpers.subscription_traffic_block(user, t)

    assert "Трафик: <b>50 ГБ</b>" in block
    assert "Следующий сброс" not in block


def test_missing_reset_date_or_unknown_mode_hides_the_date():
    t = get_translations("ru")

    assert "Следующий сброс" not in helpers.subscription_traffic_block(
        {**USER, "traffic_reset_at": None}, t,
    )
    assert "Следующий сброс" not in helpers.subscription_traffic_block(
        {**USER, "traffic_reset_mode": "unknown"}, t,
    )


def test_old_backend_without_traffic_fields_keeps_subscription_text_clean():
    t = get_translations("ru")
    user = {
        key: value for key, value in USER.items()
        if key not in {"traffic_limit_bytes", "traffic_used_bytes", "traffic_reset_mode", "traffic_reset_at"}
    }

    assert helpers.subscription_traffic_block(user, t) == ""


async def test_connection_screen_renders_traffic_and_reset_date(monkeypatch):
    async def active_user(*_args, **_kwargs):
        return USER

    monkeypatch.setattr(menu, "get_user_or_error", active_user)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("ru"))

    text, kwargs = call.message.edits[-1]
    assert "Трафик: <b>50 ГБ</b>" in text
    assert "09.12.2026" in text
    assert kwargs["reply_markup"] is not None
    assert call.answers == 1


async def test_connection_screen_hides_link_in_spoiler_without_client_list(monkeypatch):
    async def active_user(*_args, **_kwargs):
        return USER

    monkeypatch.setattr(menu, "get_user_or_error", active_user)
    call = _Call()

    await menu.cb_connection(call, _State(), get_translations("ru"))

    text, _ = call.message.edits[-1]
    assert "<b>Мой тариф</b>" in text
    assert "<tg-spoiler><code>https://subscription.example/abc</code></tg-spoiler>" in text
    assert "v2RayTun" not in text
    assert "InCy" not in text
    assert "VLESS" not in text
    assert "Поддерживаемые клиенты" not in text
