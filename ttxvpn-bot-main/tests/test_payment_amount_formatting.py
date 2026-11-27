from handlers.payment.common import _heleket_amount_line, _moxin_amount_line, _platega_amount_line
from keyboards.inline import periods_keyboard
from middlewares.i18n import get_translations

RU = get_translations("ru")
EN = get_translations("en")


def test_heleket_amount_line_hides_missing_crypto_amount_without_markup():
    result = {
        "rub_amount": 500,
        "crypto_amount": None,
        "currency": "USDT",
        "markup_percent": 0,
    }

    assert _heleket_amount_line(result, RU) == "500 ₽"


def test_heleket_amount_line_hides_missing_crypto_amount_with_markup():
    result = {
        "rub_amount": 500,
        "crypto_amount": None,
        "currency": "USDT",
        "markup_percent": 7,
    }

    assert _heleket_amount_line(result, RU) == "500 ₽ (наценка 7%)"


def test_heleket_amount_line_shows_crypto_amount_in_english():
    result = {
        "rub_amount": 500,
        "crypto_amount": "5.4",
        "currency": "USDT",
        "markup_percent": 2.5,
    }

    assert _heleket_amount_line(result, EN) == "500 ₽ → 5.4 USDT (markup 2.5%)"


def test_platega_amount_line_localizes_markup():
    rub = {"display_currency": "RUB", "display_amount": 515, "rub_amount": 500, "markup_percent": 3.0}
    usd = {"display_currency": "USD", "display_amount": 5.5, "rub_amount": 500, "markup_percent": 0}

    assert _platega_amount_line(rub, RU) == "515 ₽ (наценка 3%)"
    assert _platega_amount_line(rub, EN) == "515 ₽ (markup 3%)"
    assert _platega_amount_line(usd, EN) == "500 ₽ → 5.5 USD"


def test_moxin_amount_line_localizes_markup():
    result = {"display_amount": "105.00", "markup_percent": "2.50"}

    assert _moxin_amount_line(result, EN) == "105.00 ₽ (markup 2.5%)"


def test_period_buttons_follow_interface_language():
    periods = [{"id": 1, "duration_days": 30, "price": 199}]

    ru_button = periods_keyboard(5, periods, RU).inline_keyboard[0][0]
    en_button = periods_keyboard(5, periods, EN).inline_keyboard[0][0]

    assert ru_button.text == "30 дн. — 199 ₽"
    assert en_button.text == "30 days — 199 ₽"
