import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

_INIT_DATA_MAX_AGE_SECONDS = 24 * 3600


def _compute_hash(data_check_string: str, bot_token: str) -> str:
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()


def validate_init_data(init_data: str) -> dict:
    from app.config import settings

    if not settings.bot_token:
        raise ValueError("bot token not configured")

    pairs = parse_qsl(init_data, keep_blank_values=True)
    fields = dict(pairs)

    received_hash = fields.pop("hash", None)
    if not received_hash:
        raise ValueError("missing hash")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    expected_hash = _compute_hash(data_check_string, settings.bot_token)

    if not hmac.compare_digest(expected_hash, received_hash):
        raise ValueError("hash mismatch")

    auth_date = fields.get("auth_date")
    if not auth_date or time.time() - int(auth_date) > _INIT_DATA_MAX_AGE_SECONDS:
        raise ValueError("expired auth_date")

    user_raw = fields.get("user")
    if not user_raw:
        raise ValueError("missing user field")

    try:
        user = json.loads(user_raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("invalid user field") from exc

    if "id" not in user:
        raise ValueError("user field missing id")

    return user
