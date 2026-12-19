import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import TelegramLoginCode, TelegramLoginRateLimit, User
from app.schemas.user import UserCreate
from app.services import ban
from app.services import redis_client
from app.services import terms_consent
from app.services import user_service

_CODE_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_CODE_LENGTH = 8
_CODE_GEN_MAX_ATTEMPTS = 20

_RATE_LIMIT_MAX_REQUESTS_PER_USER = 5
_RATE_LIMIT_WINDOW_SECONDS = 600

_LOGIN_CODE_KEY_PREFIX = "tgcode"
_LOGIN_POLL_KEY_PREFIX = "tgcodepoll"
_LOGIN_RATE_KEY_PREFIX = "tgloginrl"
_RATE_KEY_TTL_FACTOR = 2

_POLL_CLAIM_LUA = """
if redis.call('HSETNX', KEYS[1], 'consumed_at', ARGV[1]) == 1 then
    return redis.call('HGET', KEYS[1], 'user_id')
end
return false
"""


def _rate_limit_max_requests() -> int:
    from app.services.rate_limit import shared_address_factor

    return _RATE_LIMIT_MAX_REQUESTS_PER_USER * shared_address_factor()


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _normalize_code(code: str) -> str:
    return code.strip().upper()


def _generate_code_candidate() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))


async def check_rate_limit(db: AsyncSession, client_ip: str) -> bool:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            now = datetime.now(timezone.utc)
            start_ts = int(now.timestamp()) // _RATE_LIMIT_WINDOW_SECONDS * _RATE_LIMIT_WINDOW_SECONDS
            key = f"{_LOGIN_RATE_KEY_PREFIX}:{_hash(client_ip)}:{start_ts}"
            async with client.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, _RATE_LIMIT_WINDOW_SECONDS * _RATE_KEY_TTL_FACTOR)
                values = await pipe.execute()
            return int(values[0]) <= _rate_limit_max_requests()
        except Exception:
            redis_client.note_fallback("login-code rate limit")

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=_RATE_LIMIT_WINDOW_SECONDS)
    client_ip_hash = _hash(client_ip)
    table = TelegramLoginRateLimit.__table__
    stmt = (
        pg_insert(TelegramLoginRateLimit)
        .values(client_ip_hash=client_ip_hash, window_started_at=now, request_count=1)
        .on_conflict_do_update(
            index_elements=[TelegramLoginRateLimit.client_ip_hash],
            set_={
                "window_started_at": case(
                    (table.c.window_started_at < cutoff, now),
                    else_=table.c.window_started_at,
                ),
                "request_count": case(
                    (table.c.window_started_at < cutoff, 1),
                    else_=table.c.request_count + 1,
                ),
            },
        )
        .returning(TelegramLoginRateLimit.request_count)
    )
    count = await db.scalar(stmt)
    await db.commit()
    return (count or 0) <= _rate_limit_max_requests()


async def _create_login_code_redis(
    client, *, campaign_id: int | None, terms_accepted: bool
) -> tuple[str, str, datetime]:
    ttl = settings.telegram_login_code_ttl_seconds
    for _ in range(_CODE_GEN_MAX_ATTEMPTS):
        code = _generate_code_candidate()
        code_hash = _hash(code)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=ttl)
        key = f"{_LOGIN_CODE_KEY_PREFIX}:{code_hash}"
        if not await client.hsetnx(key, "expires_at", str(int(expires_at.timestamp()))):
            continue
        poll_token = secrets.token_urlsafe(32)
        await client.hset(
            key,
            mapping={
                "poll_token_hash": _hash(poll_token),
                "campaign_id": str(campaign_id) if campaign_id is not None else "",
                "terms_accepted": "1" if terms_accepted else "0",
            },
        )
        await client.expire(key, ttl)
        await client.set(f"{_LOGIN_POLL_KEY_PREFIX}:{_hash(poll_token)}", code_hash, ex=ttl)
        return code, poll_token, expires_at
    raise RuntimeError("failed to generate a unique telegram login code after max attempts")


async def create_login_code(
    db: AsyncSession, *, campaign_id: int | None = None, terms_accepted: bool = False
) -> tuple[str, str, datetime]:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _create_login_code_redis(
                client, campaign_id=campaign_id, terms_accepted=terms_accepted
            )
        except Exception:
            redis_client.note_fallback("login-code creation")

    for _ in range(_CODE_GEN_MAX_ATTEMPTS):
        code = _generate_code_candidate()
        code_hash = _hash(code)
        existing = await db.scalar(select(TelegramLoginCode.id).where(TelegramLoginCode.code_hash == code_hash))
        if existing is None:
            break
    else:
        raise RuntimeError("failed to generate a unique telegram login code after max attempts")

    poll_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.telegram_login_code_ttl_seconds)
    db.add(TelegramLoginCode(
        code_hash=code_hash,
        poll_token_hash=_hash(poll_token),
        campaign_id=campaign_id,
        terms_accepted=terms_accepted,
        expires_at=expires_at,
    ))
    await db.commit()
    return code, poll_token, expires_at


async def _confirm_login_code_redis(
    db: AsyncSession, client, code: str, telegram_id: int
) -> tuple[str, User | None]:
    key = f"{_LOGIN_CODE_KEY_PREFIX}:{_hash(_normalize_code(code))}"
    data = await client.hgetall(key)
    if not data:
        return "code_not_found", None

    now = datetime.now(timezone.utc)
    if int(data["expires_at"]) < int(now.timestamp()):
        return "code_expired", None
    if data.get("confirmed_at"):
        return "code_already_used", None
    if data.get("terms_accepted") != "1":
        return "terms_required", None

    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if user is not None and await user_service.refresh_ban_state(db, user):
        return "banned", user

    if not await client.hsetnx(key, "confirmed_at", str(int(now.timestamp()))):
        return "code_already_used", None

    try:
        if user is None:
            active_ban = await ban.get_active_ban(db, telegram_id)
            if active_ban is not None:
                await client.hdel(key, "confirmed_at")
                return "banned", None
            campaign_id = int(data["campaign_id"]) if data.get("campaign_id") else None
            user, _ = await user_service.get_or_create_user(
                db,
                UserCreate(telegram_id=telegram_id),
                campaign_id=campaign_id,
                terms_accepted_at=now,
            )
        elif terms_consent.record_terms_accepted(user, now):
            await db.commit()
            await db.refresh(user)
        await client.hset(key, mapping={"user_id": str(user.id)})
    except Exception:
        await client.hdel(key, "confirmed_at")
        raise
    return "confirmed", None


async def confirm_login_code(db: AsyncSession, code: str, telegram_id: int) -> tuple[str, User | None]:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _confirm_login_code_redis(db, client, code, telegram_id)
        except Exception:
            redis_client.note_fallback("login-code confirmation")

    result = await db.execute(
        select(TelegramLoginCode)
        .where(TelegramLoginCode.code_hash == _hash(_normalize_code(code)))
        .with_for_update()
    )
    row = result.scalar_one_or_none()
    if row is None:
        return "code_not_found", None

    now = datetime.now(timezone.utc)
    if row.expires_at < now:
        return "code_expired", None
    if row.confirmed_at is not None:
        return "code_already_used", None
    if not row.terms_accepted:
        return "terms_required", None

    user = await user_service.get_user_by_telegram_id(db, telegram_id)
    if user is not None and await user_service.refresh_ban_state(db, user):
        return "banned", user

    row.confirmed_at = now
    await db.flush()
    if user is None:
        active_ban = await ban.get_active_ban(db, telegram_id)
        if active_ban is not None:
            await db.rollback()
            return "banned", None
        user, _ = await user_service.get_or_create_user(
            db,
            UserCreate(telegram_id=telegram_id),
            campaign_id=row.campaign_id,
            terms_accepted_at=now,
        )
    elif terms_consent.record_terms_accepted(user, now):
        await db.flush()
    row.user_id = user.id
    await db.commit()
    return "confirmed", None


async def _poll_login_code_redis(client, poll_token: str) -> tuple[str, int | None]:
    code_hash = await client.get(f"{_LOGIN_POLL_KEY_PREFIX}:{_hash(poll_token)}")
    if not code_hash:
        return "expired", None
    key = f"{_LOGIN_CODE_KEY_PREFIX}:{code_hash}"
    data = await client.hgetall(key)
    if not data:
        return "expired", None

    now = datetime.now(timezone.utc)
    if data.get("consumed_at") or int(data["expires_at"]) < int(now.timestamp()):
        return "expired", None
    if not data.get("confirmed_at") or not data.get("user_id"):
        return "pending", None

    user_id = await client.eval(_POLL_CLAIM_LUA, 1, key, str(int(now.timestamp())))
    if not user_id:
        return "expired", None
    return "confirmed", int(user_id)


async def poll_login_code(db: AsyncSession, poll_token: str) -> tuple[str, int | None]:
    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _poll_login_code_redis(client, poll_token)
        except Exception:
            redis_client.note_fallback("login-code polling")

    result = await db.execute(
        select(TelegramLoginCode).where(TelegramLoginCode.poll_token_hash == _hash(poll_token))
    )
    row = result.scalar_one_or_none()
    if row is None:
        return "expired", None

    now = datetime.now(timezone.utc)
    if row.consumed_at is not None or row.expires_at < now:
        return "expired", None
    if row.confirmed_at is None:
        return "pending", None
    if row.user_id is None:
        return "pending", None

    claim = await db.execute(
        update(TelegramLoginCode)
        .where(TelegramLoginCode.id == row.id, TelegramLoginCode.consumed_at.is_(None))
        .values(consumed_at=now)
    )
    await db.commit()
    if claim.rowcount == 0:
        return "expired", None
    return "confirmed", row.user_id
