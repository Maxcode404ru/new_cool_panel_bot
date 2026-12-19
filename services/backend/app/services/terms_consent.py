from datetime import datetime, timezone

from fastapi import HTTPException, status

from app.models import User


def require_query_consent(value: str | None) -> None:
    if value != "true":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="terms_required")


def require_json_consent(value: object) -> None:
    if value is not True:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="terms_required")


def record_terms_accepted(user: User, accepted_at: datetime | None = None) -> bool:
    if user.terms_accepted_at is not None:
        return False
    user.terms_accepted_at = accepted_at or datetime.now(timezone.utc)
    return True
