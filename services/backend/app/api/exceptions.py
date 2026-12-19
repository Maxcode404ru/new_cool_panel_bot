import logging
import re

from fastapi import HTTPException

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


class ExpectedHTTPException(HTTPException):
    log_level = logging.WARNING


class ProviderHTTPException(HTTPException):
    def __init__(self, *, status_code: int, detail: str, provider_detail: str | None = None):
        super().__init__(status_code=status_code, detail=detail)
        self.provider_detail = (
            _CONTROL_CHARS.sub(" ", provider_detail)[:200] if provider_detail else None
        )
