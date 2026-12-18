"""Recognize explicit provider messages without guessing from transport errors."""

import re

_EXPLICIT = re.compile(
    r"(?:minimum\s+(?:payment\s+)?amount\s*(?:(?:is|of)\s*|:\s*)?\d|"
    r"amount\s+(?:is\s+)?(?:below|less than)\s+(?:the\s+)?minimum|"
    r"минимальн\w*\s+сумм\w*\s*(?:(?:составляет|от)\s*|:\s*)?\d|"
    r"сумм\w*\s+(?:меньше|ниже)\s+минимальн\w*|"
    r"сумм\w*\s+слишком\s+мал\w*|"
    r"amount\s+(?:is\s+)?too\s+small)",
    re.IGNORECASE,
)


def is_explicit_minimum_rejection(status: int, message: object, *, provider_rejected: bool = False) -> bool:
    """Use only clear client-error messages; a refusal does not prove no invoice exists."""
    if status not in (400, 409, 422) and not (status == 200 and provider_rejected):
        return False

    def scan(value: object, depth: int) -> bool:
        if depth > 3:
            return False
        if isinstance(value, str):
            return bool(_EXPLICIT.search(value[:2000]))
        if isinstance(value, list):
            return any(scan(item, depth + 1) for item in value[:20])
        if isinstance(value, dict):
            return any(scan(value.get(key), depth + 1) for key in ("message", "msg", "detail", "error", "errors"))
        return False

    return scan(message, 0)


def response_has_minimum_rejection(response) -> bool:
    try:
        value = response.json()
    except ValueError:
        value = response.text
    return is_explicit_minimum_rejection(response.status_code, value)
