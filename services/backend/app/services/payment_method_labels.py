"""Canonical English payment-method names shared by API responses.

The project displays payment-method names in English in every locale and keeps
internal method keys aligned with those names (``card_mir``, ``sbp``,
``crypto``, ``stars``).  Every supported card method accepts MIR cards only;
provider integrations translate the internal key to their own required value at
the API boundary.
"""

PAYMENT_METHOD_DISPLAY_NAMES: dict[tuple[str, str], str] = {
    ("2328pay", "crypto"): "CRYPTO",
    ("anore", "sbp"): "SBP",
    ("anore", "card_mir"): "CARD MIR",
    ("anore", "yoomoney"): "YOOMONEY",
    ("anore", "crypto"): "CRYPTO",
    ("cispay", "sbp"): "SBP",
    # cisPay exposes a single CARD method; the shop accepts MIR cards only.
    ("cispay", "card_mir"): "CARD MIR",
    ("cispay", "crypto"): "CRYPTO",
    ("rollypay", "sbp"): "SBP",
    ("rollypay", "card_mir"): "CARD MIR",
    ("rollypay", "crypto"): "CRYPTO",
    ("moxin", "sbp"): "SBP",
    ("moxin", "crypto"): "CRYPTO",
    ("heleket", "crypto"): "CRYPTO",
    ("platega", "sbp"): "SBP",
    ("platega", "card_mir"): "CARD MIR",
    ("platega", "crypto"): "CRYPTO",
    ("stars", "stars"): "STARS",
    ("telegram_stars", "stars"): "STARS",
}

# Older clients may still send pre-MIR-only card keys.  They are accepted at
# the request boundary and normalized to ``card_mir``; responses and stored
# payment rows always use the canonical key.  Removed international-card and
# ERIP keys are intentionally absent and rejected instead of being redirected
# to MIR.
LEGACY_PAYMENT_METHOD_KEY_ALIASES: dict[tuple[str, str], str] = {
    ("anore", "mir_card"): "card_mir",
    ("anore", "card"): "card_mir",
    ("cispay", "mir_card"): "card_mir",
    ("cispay", "card"): "card_mir",
    ("platega", "ru_card"): "card_mir",
    ("rollypay", "mir_card"): "card_mir",
    ("rollypay", "card"): "card_mir",
}

# Reserved display-only names.  No provider currently accepts these methods,
# so they are intentionally absent from SUPPORTED_PAYMENT_METHODS and cannot be
# created through the admin API until a provider integration is added.
RESERVED_PAYMENT_METHOD_DISPLAY_NAMES: dict[str, str] = {
    "google_pay": "GOOGLE PAY",
    "apple_pay": "APPLE PAY",
    "paypal": "PAYPAL",
    "alipay": "ALIPAY",
}


def canonical_payment_method_key(provider: str | None, method_key: str | None) -> str | None:
    """Return the canonical internal key, accepting legacy aliases."""
    if not method_key:
        return None
    normalized_key = method_key.strip().lower()
    normalized_provider = (provider or "").strip().lower()
    return LEGACY_PAYMENT_METHOD_KEY_ALIASES.get(
        (normalized_provider, normalized_key), normalized_key
    )


def payment_method_display_name(provider: str | None, method_key: str | None) -> str | None:
    """Return the canonical English label for a provider/method pair."""
    normalized_key = canonical_payment_method_key(provider, method_key)
    if normalized_key is None:
        return None
    label = PAYMENT_METHOD_DISPLAY_NAMES.get(((provider or "").strip().lower(), normalized_key))
    if label is not None:
        return label
    label = RESERVED_PAYMENT_METHOD_DISPLAY_NAMES.get(normalized_key)
    if label is not None:
        return label
    return normalized_key.replace("_", " ").replace("-", " ").upper()
