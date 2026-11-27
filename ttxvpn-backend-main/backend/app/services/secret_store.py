from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApplicationSecret
from app.services.secret_encryption import decrypt_secret, encrypt_secret


async def get_secret_row(db: AsyncSession, name: str) -> ApplicationSecret | None:
    return await db.get(ApplicationSecret, name)


async def get_secret(
    db: AsyncSession,
    name: str,
    category: str,
    *,
    default: str | None = None,
) -> str | None:
    row = await get_secret_row(db, name)
    if row is None or not row.ciphertext:
        return default
    if row.category != category:
        raise ValueError("secret_category_mismatch")
    return decrypt_secret(row.ciphertext, category)


async def set_secret(
    db: AsyncSession,
    name: str,
    category: str,
    value: str | None,
    *,
    actor_user_id: int | None = None,
) -> ApplicationSecret:
    row = await db.get(ApplicationSecret, name)
    if row is None:
        row = ApplicationSecret(name=name, category=category)
        db.add(row)
    elif row.category != category:
        raise ValueError("secret_category_mismatch")

    row.category = category
    row.ciphertext = encrypt_secret(value, category) if value else None
    row.key_version = "1"
    row.configured_at = datetime.now(timezone.utc) if value else None
    row.updated_by_user_id = actor_user_id
    return row


async def import_secret_if_missing(
    db: AsyncSession,
    name: str,
    category: str,
    value: str | None,
) -> bool:
    if not value:
        return False
    row = await db.get(ApplicationSecret, name)
    if row is not None:
        return False
    await set_secret(db, name, category, value)
    return True
