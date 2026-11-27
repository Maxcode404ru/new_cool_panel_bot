import hashlib
import hmac
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminRateLimitRule, AdminRateLimitSettings, RateLimitCounter, User
from app.services import redis_client

logger = logging.getLogger(__name__)

RATE_LIMIT_RULE_KEYS = (
    "public",
    "auth",
    "telegram_login",
    "cabinet_read",
    "cabinet_write",
    "payments",
    "promotions",
    "referrals",
    "support",
    "admin",
    "sse",
)
CLIENT_TYPES = ("frontend", "bot", "both")
IDENTITIES = ("ip", "user", "user_and_ip")

DEFAULT_GLOBAL = {"window_seconds": 60, "requests": 120, "burst": 30}

_USER_RULES = {
    "cabinet_read": {"identity": "user", "window_seconds": 60, "requests": 180, "burst": 30, "client_types": "frontend"},
    "cabinet_write": {"identity": "user", "window_seconds": 60, "requests": 60, "burst": 15, "client_types": "frontend"},
    "payments": {"identity": "user", "window_seconds": 3600, "requests": 10, "burst": 3, "client_types": "both"},
    "referrals": {"identity": "user", "window_seconds": 3600, "requests": 3, "burst": 1, "client_types": "both"},
    "support": {"identity": "user", "window_seconds": 60, "requests": 20, "burst": 5, "client_types": "both"},
    "admin": {"identity": "user", "window_seconds": 60, "requests": 240, "burst": 40, "client_types": "frontend"},
    "sse": {"identity": "user", "window_seconds": 60, "requests": 12, "burst": 4, "client_types": "both"},
    "promotions": {"identity": "user", "window_seconds": 60, "requests": 5, "burst": 2, "client_types": "both"},
}

_SHARED_ADDRESS_RULES = {
    "public": {"identity": "ip", "window_seconds": 60, "requests": 20, "burst": 5, "client_types": "both"},
    "auth": {"identity": "ip", "window_seconds": 60, "requests": 5, "burst": 2, "client_types": "both"},
    "telegram_login": {"identity": "ip", "window_seconds": 600, "requests": 5, "burst": 2, "client_types": "frontend"},
}

DEFAULT_RULES = {**_SHARED_ADDRESS_RULES, **_USER_RULES}

GLOBAL_USER_KEY = "global_user"


def shared_address_factor() -> int:
    return max(1, settings.rate_limit_shared_ip_users)


def scaled_for_shared_address(value: int) -> int:
    return value * shared_address_factor()

_POLICY_CACHE_TTL = 5.0
_policy_cache: tuple[float, "RateLimitPolicy"] | None = None
_PATH_USER_RE = re.compile(r"^/api/(?:users|referral)/(?P<telegram_id>[0-9]+)(?:/|$)")


@dataclass(frozen=True)
class RateLimitRuleSnapshot:
    key: str
    enabled: bool
    identity: str
    window_seconds: int
    requests: int
    burst: int
    client_types: str

    @property
    def limit(self) -> int:
        return self.requests + self.burst



@dataclass(frozen=True)
class RateLimitPolicy:
    enabled: bool
    global_window_seconds: int
    global_requests: int
    global_burst: int
    rules: tuple[RateLimitRuleSnapshot, ...]
    updated_at: datetime | None = None

    @property
    def global_limit(self) -> int:
        return self.global_requests + self.global_burst


    def rule(self, key: str) -> RateLimitRuleSnapshot | None:
        return next((item for item in self.rules if item.key == key), None)


def _default_rule(key: str, values: dict) -> RateLimitRuleSnapshot:
    if key in _SHARED_ADDRESS_RULES:
        factor = shared_address_factor()
        values = {
            **values,
            "requests": values["requests"] * factor,
            "burst": values["burst"] * factor,
        }
    return RateLimitRuleSnapshot(key=key, enabled=True, **values)


def default_rate_limit_policy() -> RateLimitPolicy:
    return RateLimitPolicy(
        enabled=True,
        global_window_seconds=DEFAULT_GLOBAL["window_seconds"],
        global_requests=DEFAULT_GLOBAL["requests"],
        global_burst=DEFAULT_GLOBAL["burst"],
        rules=tuple(
            _default_rule(key, values) for key, values in DEFAULT_RULES.items()
        ),
    )


def invalidate_policy_cache() -> None:
    global _policy_cache
    _policy_cache = None


def _policy_from_rows(
    settings_row: AdminRateLimitSettings | None,
    rules: list[AdminRateLimitRule],
) -> RateLimitPolicy:
    defaults = default_rate_limit_policy()
    global_values = {
        "global_window_seconds": settings_row.global_window_seconds if settings_row else defaults.global_window_seconds,
        "global_requests": settings_row.global_requests if settings_row else defaults.global_requests,
        "global_burst": settings_row.global_burst if settings_row else defaults.global_burst,
    }
    by_key = {row.key: row for row in rules}
    snapshots = tuple(
        RateLimitRuleSnapshot(
            key=key,
            enabled=by_key[key].enabled if key in by_key else default.enabled,
            identity=by_key[key].identity if key in by_key else default.identity,
            window_seconds=by_key[key].window_seconds if key in by_key else default.window_seconds,
            requests=by_key[key].requests if key in by_key else default.requests,
            burst=by_key[key].burst if key in by_key else default.burst,
            client_types=by_key[key].client_types if key in by_key else default.client_types,
        )
        for key, default in ((item.key, item) for item in defaults.rules)
    )
    updated_values = [row.updated_at for row in rules]
    if settings_row is not None:
        updated_values.append(settings_row.updated_at)
    return RateLimitPolicy(
        enabled=settings_row.enabled if settings_row else defaults.enabled,
        rules=snapshots,
        updated_at=max(updated_values, default=None),
        **global_values,
    )


async def get_rate_limit_policy(db: AsyncSession, *, force_refresh: bool = False) -> RateLimitPolicy:
    global _policy_cache
    now = time.monotonic()
    if not force_refresh and _policy_cache is not None and now - _policy_cache[0] < _POLICY_CACHE_TTL:
        return _policy_cache[1]
    settings_row = await db.scalar(
        select(AdminRateLimitSettings)
        .where(AdminRateLimitSettings.id == 1)
        .execution_options(populate_existing=True)
    )
    result = await db.execute(select(AdminRateLimitRule))
    policy = _policy_from_rows(settings_row, list(result.scalars().all()))
    _policy_cache = (now, policy)
    return policy


def validate_limit_value(name: str, value: int) -> int:
    bounds = {
        "window_seconds": (1, 86400),
        "requests": (1, 100000),
        "burst": (0, 10000),
    }
    minimum, maximum = bounds[name]
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise ValueError(f"invalid_rate_limit_{name}")
    return value


def validate_rule_values(identity: str, client_types: str) -> None:
    if identity not in IDENTITIES:
        raise ValueError("invalid_rate_limit_identity")
    if client_types not in CLIENT_TYPES:
        raise ValueError("invalid_rate_limit_client_types")


def safe_ip(request_host: str | None) -> str:
    return request_host or "unknown"


def identity_hash(kind: str, value: str) -> str:
    raw = f"{kind}:{value}".encode("utf-8")
    return hmac.new(settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def window_start(now: datetime, seconds: int) -> datetime:
    timestamp = int(now.timestamp()) // seconds * seconds
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


async def user_id_from_path(db: AsyncSession, path: str) -> int | None:
    match = _PATH_USER_RE.match(path)
    if not match:
        return None
    return await db.scalar(select(User.id).where(User.telegram_id == int(match.group("telegram_id"))))


async def user_id_from_telegram_id(db: AsyncSession, telegram_id: int | None) -> int | None:
    if telegram_id is None:
        return None
    return await db.scalar(select(User.id).where(User.telegram_id == telegram_id))


_MERGE_CACHE_TTL = 30.0
_MERGE_CACHE_MAX = 4096
_merge_cache: dict[int, tuple[float, int | None]] = {}


def invalidate_merge_cache() -> None:
    _merge_cache.clear()


async def _merge_target(db: AsyncSession, user_id: int) -> int | None:
    now = time.monotonic()
    cached = _merge_cache.get(user_id)
    if cached is not None and now - cached[0] < _MERGE_CACHE_TTL:
        return cached[1]
    target = await db.scalar(select(User.merged_into_user_id).where(User.id == user_id))
    if len(_merge_cache) >= _MERGE_CACHE_MAX:
        _merge_cache.clear()
    _merge_cache[user_id] = (now, target)
    return target


async def canonical_user_id(db: AsyncSession, user_id: int | None) -> int | None:
    current = user_id
    for _ in range(5):
        if current is None:
            return None
        target = await _merge_target(db, current)
        if target is None:
            return current
        current = target
    return current


_RATE_LIMIT_KEY_PREFIX = "rl"
_RATE_LIMIT_KEY_TTL_FACTOR = 2


async def _consume_buckets_redis(client, buckets: tuple["_Bucket", ...], now: datetime) -> tuple[bool, int]:
    """Consume fixed-window counters in Redis with the PostgreSQL semantics.

    Each bucket is one INCR in a single MULTI/EXEC block; the TTL is refreshed
    on every hit so a counter disappears shortly after its window goes cold.
    """
    if not buckets:
        return True, 0

    expectations: list[tuple[_Bucket, datetime]] = []
    seen: set[str] = set()
    async with client.pipeline(transaction=True) as pipe:
        for bucket in buckets:
            start = window_start(now, bucket.window_seconds)
            digest = identity_hash(bucket.counter_key, bucket.identity)
            key = f"{_RATE_LIMIT_KEY_PREFIX}:{bucket.counter_key}:{digest}:{int(start.timestamp())}"
            if key in seen:
                continue
            seen.add(key)
            pipe.incr(key)
            pipe.expire(key, bucket.window_seconds * _RATE_LIMIT_KEY_TTL_FACTOR)
            expectations.append((bucket, start))
        values = await pipe.execute()

    retry_after = 0
    for (bucket, start), count in zip(expectations, values[0::2]):
        if count <= bucket.limit:
            continue
        remaining = int((start + timedelta(seconds=bucket.window_seconds) - now).total_seconds())
        retry_after = max(retry_after, max(1, remaining))
    return retry_after == 0, retry_after


async def consume_counter(
    db: AsyncSession,
    counter_key: str,
    identity: str,
    now: datetime,
    window_seconds: int,
    limit: int,
) -> tuple[bool, int]:
    start = window_start(now, window_seconds)
    digest = identity_hash(counter_key, identity)
    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _consume_buckets_redis(
                client, (_Bucket(counter_key, identity, window_seconds, limit),), now
            )
        except Exception:
            redis_client.note_fallback("counter consumption")
    statement = (
        pg_insert(RateLimitCounter)
        .values(rule_key=counter_key, identity_hash=digest, window_start=start, count=1)
        .on_conflict_do_update(
            index_elements=[RateLimitCounter.rule_key, RateLimitCounter.identity_hash, RateLimitCounter.window_start],
            set_={"count": RateLimitCounter.count + 1, "updated_at": now},
        )
        .returning(RateLimitCounter.count)
    )
    count = int((await db.execute(statement)).scalar_one())
    return count <= limit, max(1, int((start + timedelta(seconds=window_seconds) - now).total_seconds()))


@dataclass(frozen=True)
class _Bucket:
    counter_key: str
    identity: str
    window_seconds: int
    limit: int


def _bot_rule_bucket(rule: RateLimitRuleSnapshot, ip_value: str, user_id: int | None) -> _Bucket:
    if user_id is not None:
        return _Bucket(rule.key, f"user:{user_id}", rule.window_seconds, rule.limit)
    limit = rule.limit if rule.identity == "ip" else scaled_for_shared_address(rule.limit)
    return _Bucket(rule.key, f"ip:{ip_value}", rule.window_seconds, limit)


def plan_buckets(
    policy: RateLimitPolicy,
    rule_key: str,
    client_type: str,
    ip_value: str,
    user_id: int | None,
) -> tuple[_Bucket, ...]:
    if not policy.enabled:
        return ()

    buckets: list[_Bucket] = []
    if user_id is not None:
        buckets.append(_Bucket(
            GLOBAL_USER_KEY, f"user:{user_id}",
            policy.global_window_seconds, policy.global_limit,
        ))

    rule = policy.rule(rule_key)
    if rule is None or not rule.enabled or (rule.client_types not in {"both", client_type}):
        rule = policy.rule("public")
    if rule is None or not rule.enabled:
        return tuple(buckets)

    if client_type == "bot":
        buckets.append(_bot_rule_bucket(rule, ip_value, user_id))
        return tuple(buckets)

    if rule.identity in {"user", "user_and_ip"}:
        identity = f"user:{user_id}" if user_id is not None else f"user:{ip_value}"
        buckets.append(_Bucket(rule.key, identity, rule.window_seconds, rule.limit))
    if rule.identity in {"ip", "user_and_ip"}:
        buckets.append(_Bucket(rule.key, f"ip:{ip_value}", rule.window_seconds, rule.limit))
    return tuple(buckets)


async def consume_buckets(
    db: AsyncSession, buckets: tuple[_Bucket, ...], now: datetime
) -> tuple[bool, int]:
    if not buckets:
        return True, 0

    client = await redis_client.get_redis()
    if client is not None:
        try:
            return await _consume_buckets_redis(client, buckets, now)
        except Exception:
            redis_client.note_fallback("counter consumption")

    rows = []
    seen: set[tuple[str, str, datetime]] = set()
    expectations: list[tuple[str, str, int, datetime, int]] = []
    for bucket in buckets:
        start = window_start(now, bucket.window_seconds)
        digest = identity_hash(bucket.counter_key, bucket.identity)
        key = (bucket.counter_key, digest, start)
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "rule_key": bucket.counter_key,
            "identity_hash": digest,
            "window_start": start,
            "count": 1,
        })
        expectations.append((bucket.counter_key, digest, bucket.limit, start, bucket.window_seconds))

    statement = (
        pg_insert(RateLimitCounter)
        .values(rows)
        .on_conflict_do_update(
            index_elements=[
                RateLimitCounter.rule_key,
                RateLimitCounter.identity_hash,
                RateLimitCounter.window_start,
            ],
            set_={"count": RateLimitCounter.count + 1, "updated_at": now},
        )
        .returning(
            RateLimitCounter.rule_key,
            RateLimitCounter.identity_hash,
            RateLimitCounter.count,
        )
    )
    result = await db.execute(statement)
    counts = {(row.rule_key, row.identity_hash): row.count for row in result}
    await db.commit()

    retry_after = 0
    for counter_key, digest, limit, start, window_seconds in expectations:
        count = counts.get((counter_key, digest))
        if count is None or count <= limit:
            continue
        remaining = int((start + timedelta(seconds=window_seconds) - now).total_seconds())
        retry_after = max(retry_after, max(1, remaining))
    return retry_after == 0, retry_after


async def consume_policy(
    db: AsyncSession,
    policy: RateLimitPolicy,
    rule_key: str,
    client_type: str,
    ip_value: str,
    user_id: int | None,
) -> tuple[bool, int]:
    buckets = plan_buckets(policy, rule_key, client_type, ip_value, user_id)
    return await consume_buckets(db, buckets, datetime.now(timezone.utc))


CLEANUP_BATCH_SIZE = 10_000


async def cleanup_rate_limit_counters(
    db: AsyncSession, older_than: datetime | None = None, *, max_batches: int = 20
) -> int:
    cutoff = older_than or datetime.now(timezone.utc) - timedelta(days=2)
    removed = 0
    for _ in range(max_batches):
        doomed = (
            select(
                RateLimitCounter.rule_key,
                RateLimitCounter.identity_hash,
                RateLimitCounter.window_start,
            )
            .where(RateLimitCounter.window_start < cutoff)
            .limit(CLEANUP_BATCH_SIZE)
            .subquery()
        )
        result = await db.execute(
            delete(RateLimitCounter).where(
                tuple_(
                    RateLimitCounter.rule_key,
                    RateLimitCounter.identity_hash,
                    RateLimitCounter.window_start,
                ).in_(select(doomed.c.rule_key, doomed.c.identity_hash, doomed.c.window_start))
            )
        )
        await db.commit()
        deleted = result.rowcount or 0
        removed += deleted
        if deleted < CLEANUP_BATCH_SIZE:
            break
    return removed
