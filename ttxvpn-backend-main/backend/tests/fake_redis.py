"""In-memory Redis fake covering the subset used by the application.

Supports the string/hash/pipeline/Lua surface of redis-py's async client that
the ephemeral stores rely on. TTLs are tracked but not expired automatically;
tests assert on stored keys instead.
"""

from datetime import datetime, timezone


class FakePipeline:
    def __init__(self, owner: "FakeRedis"):
        self._owner = owner
        self._ops: list[tuple[str, tuple]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def incr(self, key):
        self._ops.append(("incr", (key,)))

    def expire(self, key, ttl):
        self._ops.append(("expire", (key, ttl)))

    def hsetnx(self, key, field, value):
        self._ops.append(("hsetnx", (key, field, value)))

    def hset(self, key, mapping=None):
        self._ops.append(("hset", (key, mapping)))

    def hdel(self, key, *fields):
        self._ops.append(("hdel", (key, fields)))

    def set(self, key, value, ex=None, nx=False):
        self._ops.append(("set", (key, value, ex, nx)))

    async def execute(self):
        results = []
        for op, args in self._ops:
            results.append(await getattr(self._owner, op)(*args))
        self._ops.clear()
        return results


class FakeRedis:
    def __init__(self):
        self.strings: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.expires: dict[str, int] = {}
        self.deleted_keys: list[str] = []

    def _drop(self, key: str) -> None:
        self.strings.pop(key, None)
        self.hashes.pop(key, None)
        self.expires.pop(key, None)

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)

    async def ping(self) -> bool:
        return True

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self.strings:
            return False
        self.strings[key] = str(value)
        if ex is not None:
            self.expires[key] = ex
        return True

    async def get(self, key: str) -> str | None:
        return self.strings.get(key)

    async def getdel(self, key: str) -> str | None:
        value = self.strings.pop(key, None)
        if value is not None:
            self.deleted_keys.append(key)
        return value

    async def expire(self, key: str, ttl: int) -> bool:
        if key in self.strings or key in self.hashes:
            self.expires[key] = int(ttl)
            return True
        return False

    async def incr(self, key: str) -> int:
        value = int(self.strings.get(key, "0")) + 1
        self.strings[key] = str(value)
        return value

    async def hsetnx(self, key: str, field: str, value: str) -> int:
        bucket = self.hashes.setdefault(key, {})
        if field in bucket:
            return 0
        bucket[field] = str(value)
        return 1

    async def hset(self, key: str, mapping: dict[str, str] | None = None) -> int:
        bucket = self.hashes.setdefault(key, {})
        added = 0
        for field, value in (mapping or {}).items():
            if field not in bucket:
                added += 1
            bucket[field] = str(value)
        return added

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def hdel(self, key: str, *fields: str) -> int:
        bucket = self.hashes.get(key)
        if not bucket:
            return 0
        removed = 0
        for field in fields:
            if field in bucket:
                del bucket[field]
                removed += 1
        return removed

    async def eval(self, script: str, numkeys: int, key: str, arg: str) -> str | None:
        bucket = self.hashes.setdefault(key, {})
        if "consumed_at" in bucket:
            return None
        bucket["consumed_at"] = str(arg)
        return bucket.get("user_id")


def now_epoch() -> int:
    return int(datetime.now(timezone.utc).timestamp())
