import asyncio
import os
import tempfile

_LOG_TMPDIR = tempfile.mkdtemp(prefix="ttxvpn-test-logs-")
os.environ["LOG_DIR"] = _LOG_TMPDIR
os.environ["LOG_BACKUP_DIR"] = _LOG_TMPDIR

from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy.pool import NullPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.api.v1.admin_migrations as admin_migrations_module
import app.services.community_discount as community_discount_module
from app.config import settings
from app.database import Base
from app.models import ReferralCode, User
from app.services.rate_limit import invalidate_merge_cache, invalidate_policy_cache
from app.services.turnstile import invalidate_turnstile_cache
from app.services.user_service import generate_unique_referral_code

_BASE_TEST_URL = settings.database_url.rsplit("/", 1)[0] + "/ttxvpn_test"
_ADMIN_URL = settings.database_url.rsplit("/", 1)[0] + "/postgres"


def _to_dsn(async_url: str) -> str:
    return async_url.replace("postgresql+asyncpg://", "postgresql://")


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _test_database():
    db_name = urlsplit(_BASE_TEST_URL).path.lstrip("/")
    admin_conn = await asyncpg.connect(_to_dsn(_ADMIN_URL))
    try:
        await admin_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        await admin_conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await admin_conn.close()

    engine = create_async_engine(_BASE_TEST_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()

    yield

    admin_conn = await asyncpg.connect(_to_dsn(_ADMIN_URL))
    try:
        await admin_conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
    finally:
        await admin_conn.close()


@pytest_asyncio.fixture(autouse=True)
async def _redirect_background_task_db_to_test_db(_test_database, monkeypatch):
    engine = create_async_engine(_BASE_TEST_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    for module in (admin_migrations_module, community_discount_module):
        monkeypatch.setattr(module, "AsyncSessionFactory", session_factory)
    yield
    loop = asyncio.get_running_loop()
    tasks = [task for task in admin_migrations_module._running_tasks.values() if task.get_loop() is loop]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    admin_migrations_module._running_tasks.clear()
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _close_integration_http_clients():
    yield
    from app.services import http_clients

    await http_clients.close()


@pytest_asyncio.fixture(autouse=True)
async def _dispose_global_engine():
    yield
    from app.database import engine

    await engine.dispose()


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(_BASE_TEST_URL)
    async with engine.begin() as conn:
        table_names = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
        await conn.exec_driver_sql(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE")
        await conn.exec_driver_sql(
            "INSERT INTO privileges (name, is_default, sort_order) VALUES ('BASE', true, 0)"
        )

    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with async_session() as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def _block_real_remnawave_network_calls(monkeypatch):
    def _blocked(*args, **kwargs):
        raise RuntimeError(
            "Test attempted a REAL Remnawave HTTP call via remnawave._client() — "
            "mock the specific app.services.remnawave.<function> this test needs instead."
        )

    monkeypatch.setattr("app.services.remnawave._client", _blocked)


@pytest.fixture(autouse=True)
def _block_real_telegram_network_calls(monkeypatch):
    real_post = httpx.AsyncClient.post

    async def _guarded_post(self, url, *args, **kwargs):
        from app.config import settings

        target = str(url)
        local_api = settings.tech_bot_api_url.strip().rstrip("/")
        if "api.telegram.org" in target or (local_api and target.startswith(local_api)):
            raise RuntimeError(
                "Test attempted a REAL Telegram Bot API call via "
                "httpx.AsyncClient.post — mock it or the specific "
                "telegram_notify.<function> this test needs instead."
            )
        return await real_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", _guarded_post)


@pytest.fixture(autouse=True)
def _reset_rate_limit_caches():
    invalidate_policy_cache()
    invalidate_merge_cache()
    invalidate_turnstile_cache()


@pytest_asyncio.fixture
def make_user(db: AsyncSession):
    async def _make(**overrides) -> User:
        code = await generate_unique_referral_code(db)
        defaults = dict(telegram_id=None, referral_code=code)
        defaults.update(overrides)
        user = User(**defaults)
        db.add(user)
        await db.flush()
        db.add(ReferralCode(user_id=user.id, code=code, kind="auto"))
        await db.commit()
        await db.refresh(user)
        return user

    return _make


@pytest_asyncio.fixture
async def client(db: AsyncSession):
    from app.database import get_db
    from app.main import app

    async def _override_get_db():
        yield db

    app.dependency_overrides[get_db] = _override_get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def cabinet_auth():
    from app.services import telegram_auth

    def _headers(user: User) -> dict[str, str]:
        token = telegram_auth.create_session_token(
            user_id=user.id, telegram_id=user.telegram_id, permissions=[]
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture
def internal_auth() -> dict[str, str]:
    return {"X-Internal-Key": settings.internal_api_key}


@pytest.fixture(autouse=True)
def _block_real_moxin_network_calls(monkeypatch):
    real_request = httpx.AsyncClient.request

    async def guarded_request(self, method, url, *args, **kwargs):
        if str(url).startswith("https://api.moxin.io/") and not isinstance(self._transport, httpx.MockTransport):
            raise RuntimeError("Test attempted a REAL Moxin HTTP call; mock the provider request")
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", guarded_request)


@pytest.fixture(autouse=True)
def _block_real_2328pay_network_calls(monkeypatch):
    real_request = httpx.AsyncClient.request

    async def guarded_request(self, method, url, *args, **kwargs):
        if str(url).startswith("https://api.2328.io/") and not isinstance(self._transport, httpx.MockTransport):
            raise RuntimeError("Test attempted a REAL 2328 Pay HTTP call; mock the provider request")
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", guarded_request)


@pytest.fixture(autouse=True)
def _block_real_cispay_network_calls(monkeypatch):
    real_request = httpx.AsyncClient.request

    async def guarded_request(self, method, url, *args, **kwargs):
        is_cispay = str(url).startswith("https://api.cispay.app/")
        if is_cispay and not isinstance(self._transport, httpx.MockTransport):
            raise RuntimeError("Test attempted a REAL cisPay HTTP call; mock the provider request")
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", guarded_request)


@pytest.fixture(autouse=True)
def _block_real_anore_network_calls(monkeypatch):
    real_request = httpx.AsyncClient.request

    async def guarded_request(self, method, url, *args, **kwargs):
        is_anore = str(url).startswith("https://api.anore.cc/")
        if is_anore and not isinstance(self._transport, httpx.MockTransport):
            raise RuntimeError("Test attempted a REAL Anore HTTP call; mock the provider request")
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", guarded_request)


@pytest.fixture(autouse=True)
def _block_real_rollypay_network_calls(monkeypatch):
    real_request = httpx.AsyncClient.request

    async def guarded_request(self, method, url, *args, **kwargs):
        is_rollypay = str(url).startswith("https://rollypay.io/")
        if is_rollypay and not isinstance(self._transport, httpx.MockTransport):
            raise RuntimeError("Test attempted a REAL RollyPay HTTP call; mock the provider request")
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", guarded_request)
