"""Shapes GET /internal/payment-methods into what handlers/keyboards need.
Mirrors ttxvpn-backend/app/services/payment_methods.py's own shaping — kept
as a separate module since it's a different codebase, not shared code."""

# Platega's own stable method-id catalog (mirrors backend's
# app/services/platega.py METHOD_SLUGS) — the discovery endpoint only
# carries method_key; payment-creation endpoints still take the numeric id.
PLATEGA_METHOD_IDS: dict[str, int] = {
    "sbp": 2,
    "card_mir": 11,
    "crypto": 13,
}

MOXIN_PROVIDER = "moxin"
MOXIN_METHOD_KEYS = ("sbp", "crypto")
PAY2328_PROVIDER = "2328pay"
PAY2328_METHOD_KEYS = ("crypto",)
CISPAY_PROVIDER = "cispay"
CISPAY_METHOD_KEYS = ("sbp", "card_mir", "crypto")
ANORE_PROVIDER = "anore"
ANORE_METHOD_KEYS = ("sbp", "card_mir", "yoomoney", "crypto")
ROLLYPAY_PROVIDER = "rollypay"
ROLLYPAY_METHOD_KEYS = ("sbp", "card_mir", "crypto")

# Legacy card aliases accepted from existing buttons and external inputs.
# They are normalized on input; new callbacks always carry canonical `card_mir`.
_PROVIDER_LEGACY_METHOD_KEYS = {
    CISPAY_PROVIDER: {"mir_card": "card_mir", "card": "card_mir"},
    ANORE_PROVIDER: {"mir_card": "card_mir", "card": "card_mir"},
    ROLLYPAY_PROVIDER: {"mir_card": "card_mir", "card": "card_mir"},
}

_KEYED_PROVIDERS: dict[str, tuple[str, ...]] = {
    MOXIN_PROVIDER: MOXIN_METHOD_KEYS,
    PAY2328_PROVIDER: PAY2328_METHOD_KEYS,
    CISPAY_PROVIDER: CISPAY_METHOD_KEYS,
    ANORE_PROVIDER: ANORE_METHOD_KEYS,
    ROLLYPAY_PROVIDER: ROLLYPAY_METHOD_KEYS,
}

# Provider ids that callback buttons in already-sent messages may still carry:
# the pre-schema-101 Moxin id `datagio` and the pre-`2328pay` id `pay2328`.
_LEGACY_PROVIDER_IDS = {"datagio": MOXIN_PROVIDER, "pay2328": PAY2328_PROVIDER}

# The backend owns real minimums. Its legacy `min_amount_rub` field is 0 when
# there is no minimum, so the bot must not invent a local floor.
_DEFAULT_MIN_AMOUNT = 0


def canonical_provider(provider: str) -> str:
    return _LEGACY_PROVIDER_IDS.get(provider, provider)


def _canonical_provider_method_key(provider: str, method_key: str) -> str:
    return _PROVIDER_LEGACY_METHOD_KEYS.get(provider, {}).get(method_key, method_key)


def canonical_cispay_method_key(method_key: str) -> str:
    return _canonical_provider_method_key(CISPAY_PROVIDER, method_key)


def canonical_anore_method_key(method_key: str) -> str:
    return _canonical_provider_method_key(ANORE_PROVIDER, method_key)


def canonical_rollypay_method_key(method_key: str) -> str:
    return _canonical_provider_method_key(ROLLYPAY_PROVIDER, method_key)


def display_name(method: dict, lang: str | None = None) -> str:
    """Admin-configured label for the interface language.

    `display_name_ru`/`display_name_en` are the names an operator sets in the
    catalog. The canonical `display_name` remains the fallback for older
    responses and for callers without a resolved language.
    """
    if lang in ("ru", "en"):
        other = "en" if lang == "ru" else "ru"
        fields = (f"display_name_{lang}", f"display_name_{other}", "display_name")
    else:
        fields = ("display_name", "display_name_en", "display_name_ru")
    for field in fields:
        value = str(method.get(field) or "").strip()
        if value:
            return value
    return str(method.get("method_key") or "").replace("_", " ").upper()


def platega_methods(methods: list[dict]) -> list[dict]:
    """[{method_id, min_amount_rub, name}], already priority-ordered (the
    backend orders `methods` by priority)."""
    out = []
    for m in methods:
        if m["provider"] != "platega":
            continue
        method_id = PLATEGA_METHOD_IDS.get(m["method_key"])
        if method_id is None:
            continue
        out.append({
            "method_id": method_id,
            "min_amount_rub": m["min_amount_rub"],
            "name": display_name(m),
        })
    return out


def platega_min_amount(methods: list[dict], method_id: int) -> int:
    return next(
        (m["min_amount_rub"] for m in platega_methods(methods) if m["method_id"] == method_id),
        _DEFAULT_MIN_AMOUNT,
    )


def heleket_method(methods: list[dict]) -> dict | None:
    return next((m for m in methods if m["provider"] == "heleket"), None)


def heleket_currency(methods: list[dict]) -> str | None:
    """Return the default enabled currency exposed by the backend."""
    method = heleket_method(methods)
    if not method:
        return None
    options = method.get("options") or []
    if not options:
        return None
    preferred = next(
        (o for o in options if str(o.get("option_key", "")).upper() == "USDT"),
        None,
    )
    selected = preferred or options[0]
    currency = str(selected.get("option_key", "")).upper()
    return currency or None


def heleket_min_amount(methods: list[dict]) -> int:
    """Minimum for the exact enabled currency the bot will send."""
    method = heleket_method(methods)
    if not method:
        return _DEFAULT_MIN_AMOUNT
    currency = heleket_currency(methods)
    option = next(
        (o for o in (method.get("options") or []) if str(o.get("option_key", "")).upper() == currency),
        None,
    )
    return option.get("min_amount_rub", method["min_amount_rub"]) if option else _DEFAULT_MIN_AMOUNT


def moxin_method(methods: list[dict], method_key: str) -> dict | None:
    if method_key not in MOXIN_METHOD_KEYS:
        return None
    return next(
        (m for m in methods if m["provider"] == MOXIN_PROVIDER and m["method_key"] == method_key),
        None,
    )


def moxin_min_amount(methods: list[dict], method_key: str) -> int:
    method = moxin_method(methods, method_key)
    return method["min_amount_rub"] if method else _DEFAULT_MIN_AMOUNT


def pay2328_method(methods: list[dict], method_key: str = "crypto") -> dict | None:
    if method_key not in PAY2328_METHOD_KEYS:
        return None
    return next(
        (m for m in methods if m["provider"] == PAY2328_PROVIDER and m["method_key"] == method_key),
        None,
    )


def pay2328_min_amount(methods: list[dict], method_key: str = "crypto") -> int:
    method = pay2328_method(methods, method_key)
    return method["min_amount_rub"] if method else _DEFAULT_MIN_AMOUNT


def cispay_method(methods: list[dict], method_key: str) -> dict | None:
    method_key = canonical_cispay_method_key(method_key)
    if method_key not in CISPAY_METHOD_KEYS:
        return None
    return next(
        (m for m in methods if m["provider"] == CISPAY_PROVIDER and m["method_key"] == method_key),
        None,
    )


def cispay_min_amount(methods: list[dict], method_key: str) -> int:
    method = cispay_method(methods, method_key)
    return method["min_amount_rub"] if method else _DEFAULT_MIN_AMOUNT


def anore_method(methods: list[dict], method_key: str) -> dict | None:
    method_key = canonical_anore_method_key(method_key)
    if method_key not in ANORE_METHOD_KEYS:
        return None
    return next(
        (m for m in methods if m["provider"] == ANORE_PROVIDER and m["method_key"] == method_key),
        None,
    )


def anore_min_amount(methods: list[dict], method_key: str) -> int:
    method = anore_method(methods, method_key)
    return method["min_amount_rub"] if method else _DEFAULT_MIN_AMOUNT


def rollypay_method(methods: list[dict], method_key: str) -> dict | None:
    method_key = canonical_rollypay_method_key(method_key)
    if method_key not in ROLLYPAY_METHOD_KEYS:
        return None
    return next(
        (m for m in methods if m["provider"] == ROLLYPAY_PROVIDER and m["method_key"] == method_key),
        None,
    )


def rollypay_min_amount(methods: list[dict], method_key: str) -> int:
    method = rollypay_method(methods, method_key)
    return method["min_amount_rub"] if method else _DEFAULT_MIN_AMOUNT


def stars_method(methods: list[dict]) -> dict | None:
    return next((m for m in methods if m["provider"] == "stars"), None)


def stars_enabled(methods: list[dict]) -> bool:
    """GET /internal/payment-methods only ever returns enabled rows (already
    filtered server-side), so presence in the list means enabled."""
    return stars_method(methods) is not None


# Only used if the stars row or its rate_to_rub is somehow missing (e.g. a
# from-scratch backend install before an admin has touched the row) —
# should not happen in normal operation.
_STARS_RATE_DEFAULT = 1.0
_STARS_TOPUP_MIN_DEFAULT = 0


def stars_rate_to_rub(methods: list[dict]) -> float:
    """RUB per 1 Telegram Star — from payment_methods.rate_to_rub."""
    method = stars_method(methods)
    if not method:
        return _STARS_RATE_DEFAULT
    rate = method.get("rate_to_rub")
    return float(rate) if rate is not None else _STARS_RATE_DEFAULT


def stars_topup_min_amount(methods: list[dict]) -> int:
    method = stars_method(methods)
    if not method:
        return _STARS_TOPUP_MIN_DEFAULT
    return method.get("min_amount_rub") or _STARS_TOPUP_MIN_DEFAULT


def flat_methods(methods: list[dict], lang: str | None = None) -> list[dict]:
    """One entry per selectable payment method, already priority-ordered —
    mirrors the cabinet's topup-method-modal.tsx: a single flat list (SBP,
    CARD MIR, CRYPTO, Telegram Stars, ...) with no provider-first navigation.
    Each entry: {kind, min_amount_rub, name} plus `method_id` when
    kind == "platega" and `method_key` when kind is a keyed provider
    (`moxin`, `2328pay`, `cispay`, `anore` or `rollypay`). `name` is the
    operator-configured RU/EN label for `lang`. Heleket cryptocurrency is one
    row using the exact enabled currency selected below."""
    out = []
    for m in methods:
        if m["provider"] == "platega":
            method_id = PLATEGA_METHOD_IDS.get(m["method_key"])
            if method_id is None:
                continue
            out.append({
                "kind": "platega",
                "method_id": method_id,
                "min_amount_rub": m["min_amount_rub"],
                "name": display_name(m, lang),
            })
        elif m["provider"] == "heleket":
            currency = heleket_currency(methods)
            if currency is None:
                continue
            option = next(
                (o for o in (m.get("options") or []) if str(o.get("option_key", "")).upper() == currency),
                None,
            )
            out.append({
                "kind": "heleket",
                "min_amount_rub": option.get("min_amount_rub", m["min_amount_rub"]) if option else m["min_amount_rub"],
                "name": display_name(m, lang),
                "currency": currency,
            })
        elif m["provider"] in _KEYED_PROVIDERS:
            if m["method_key"] not in _KEYED_PROVIDERS[m["provider"]]:
                continue
            out.append({
                "kind": m["provider"],
                "method_key": m["method_key"],
                "min_amount_rub": m["min_amount_rub"],
                "name": display_name(m, lang),
            })
        elif m["provider"] == "stars":
            out.append({
                "kind": "stars",
                "min_amount_rub": m["min_amount_rub"],
                "name": display_name(m, lang),
            })
    return out
