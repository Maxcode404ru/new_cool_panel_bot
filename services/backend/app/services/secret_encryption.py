import base64
import binascii
import os
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_SIZE: Final = 12
_ENVELOPE_VERSION: Final = "v2"


class SecretCategory:
    AUTH = "auth"
    TELEGRAM = "telegram"
    PAYMENTS = "payments"
    STORAGE = "storage"
    INTEGRATIONS = "integrations"
    SESSION = "session"


ALL_SECRET_CATEGORIES: Final = (
    SecretCategory.AUTH,
    SecretCategory.TELEGRAM,
    SecretCategory.PAYMENTS,
    SecretCategory.STORAGE,
    SecretCategory.INTEGRATIONS,
    SecretCategory.SESSION,
)


class EncryptionKeyMissing(Exception):
    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


class SecretDecryptionError(ValueError):
    def __init__(self, message: str = "encrypted secret cannot be decrypted", *, code: str) -> None:
        super().__init__(message)
        self.code = code


def _key_setting_name(category: str) -> str:
    return f"app_encryption_key_{category}"


def _decode_key(value: str, *, category: str) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except Exception as exc:
        raise EncryptionKeyMissing(
            f"{_key_setting_name(category)} is not valid base64",
            code=f"secret_key_{category}_invalid",
        ) from exc
    if len(key) != 32:
        raise EncryptionKeyMissing(
            f"{_key_setting_name(category)} must decode to exactly 32 bytes",
            code=f"secret_key_{category}_invalid",
        )
    return key


def _get_key(category: str, *, allow_legacy: bool = True) -> bytes:
    from app.config import settings

    if category not in ALL_SECRET_CATEGORIES:
        raise EncryptionKeyMissing(
            f"unknown secret category: {category}",
            code="secret_category_invalid",
        )

    values = _key_values(category, allow_legacy=allow_legacy)
    if values:
        return _decode_key(values[0], category=category)

    legacy_code = (
        "auth_provider_encryption_key_missing"
        if category == SecretCategory.AUTH and allow_legacy
        else f"secret_key_{category}_missing"
    )
    raise EncryptionKeyMissing(
        f"{_key_setting_name(category)} is not set",
        code=legacy_code,
    )


def _key_values(category: str, *, allow_legacy: bool) -> list[str]:
    from app.config import settings

    values: list[str] = []
    current = (getattr(settings, _key_setting_name(category), "") or "").strip()
    if current:
        values.append(current)
    if allow_legacy and category == SecretCategory.AUTH:
        legacy = (getattr(settings, "auth_provider_encryption_key", "") or "").strip()
        if legacy and legacy not in values:
            values.append(legacy)
    return values


def validate_encryption_keys(categories: tuple[str, ...] = ALL_SECRET_CATEGORIES) -> None:
    for category in categories:
        _get_key(category, allow_legacy=False)


def encrypt_secret(plaintext: str, category: str = SecretCategory.AUTH) -> str:
    key = _get_key(category)
    nonce = os.urandom(_NONCE_SIZE)
    aad = category.encode()
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode(), aad)
    encoded = base64.b64encode(nonce + ciphertext).decode()
    return f"{_ENVELOPE_VERSION}:{category}:1:{encoded}"


def decrypt_secret(encoded: str, category: str = SecretCategory.AUTH) -> str:
    try:
        if encoded.startswith(f"{_ENVELOPE_VERSION}:"):
            try:
                version, stored_category, _key_version, payload = encoded.split(":", 3)
            except ValueError as exc:
                raise ValueError("invalid encrypted secret envelope") from exc
            if version != _ENVELOPE_VERSION or stored_category != category:
                raise ValueError("encrypted secret category mismatch")
            raw = base64.b64decode(payload, validate=True)
            if len(raw) <= _NONCE_SIZE:
                raise ValueError("invalid encrypted secret")
            nonce, ciphertext = raw[:_NONCE_SIZE], raw[_NONCE_SIZE:]
            return _decrypt_with_key_ring(nonce, ciphertext, category.encode(), category)

        _get_key(category)
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) <= _NONCE_SIZE:
            raise ValueError("invalid encrypted secret")
        nonce, ciphertext = raw[:_NONCE_SIZE], raw[_NONCE_SIZE:]
        return _decrypt_with_key_ring(nonce, ciphertext, None, category)
    except EncryptionKeyMissing:
        raise
    except ValueError as exc:
        if str(exc) == "encrypted secret category mismatch":
            raise
        code = (
            "auth_provider_encryption_key_invalid"
            if category == SecretCategory.AUTH
            else f"secret_key_{category}_invalid"
        )
        raise SecretDecryptionError(code=code) from exc
    except (binascii.Error, InvalidTag, UnicodeDecodeError) as exc:
        code = (
            "auth_provider_encryption_key_invalid"
            if category == SecretCategory.AUTH
            else f"secret_key_{category}_invalid"
        )
        raise SecretDecryptionError(code=code) from exc


def _decrypt_with_key_ring(nonce: bytes, ciphertext: bytes, aad: bytes | None, category: str) -> str:
    values = _key_values(category, allow_legacy=True)
    if not values:
        _get_key(category)
    last_error: Exception | None = None
    for value in values:
        try:
            return AESGCM(_decode_key(value, category=category)).decrypt(nonce, ciphertext, aad).decode()
        except InvalidTag as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise ValueError("invalid encrypted secret")
