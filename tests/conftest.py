import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from src.config import config
from src.db import Base, get_session
from src.main import app
from src.middleware import rate_limiter

_base_url, _, _db_name = config.db_config.DATABASE_URL.rpartition("/")
TEST_DB_NAME = f"{_db_name}_test"
TEST_DATABASE_URL = f"{_base_url}/{TEST_DB_NAME}"
ADMIN_DATABASE_URL = f"{_base_url}/postgres"
SYNC_TEST_DATABASE_URL = TEST_DATABASE_URL.replace("+asyncpg", "+psycopg2")


async def _ensure_test_database() -> None:
    admin = create_async_engine(
        ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DB_NAME},
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _test_database():
    asyncio.run(_ensure_test_database())

@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(engine):
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as s:
        yield s


@pytest_asyncio.fixture
async def client(engine):
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_session():
        async with Session() as s:
            yield s

    app.dependency_overrides[get_session] = override_get_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_session, None)


class FakeRedis:
    def __init__(self):
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int | None] = {}
        self.sets: dict[str, set[str]] = {}
        self.hashes: dict[str, dict[str, float]] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttl[key] = ex

    async def delete(self, *keys):
        for key in keys:
            self.data.pop(key, None)
            self.ttl.pop(key, None)

    async def exists(self, *keys):
        return sum(key in self.data for key in keys)

    async def sismember(self, name, value):
        return value in self.sets.get(name, set())

    async def hincrby(self, name, key, amount=1):
        fields = self.hashes.setdefault(name, {})
        fields[key] = fields.get(key, 0) + amount
        return fields[key]

    async def hincrbyfloat(self, name, key, amount=1.0):
        return await self.hincrby(name, key, amount)

    async def hgetall(self, name):
        return {key: str(value) for key, value in self.hashes.get(name, {}).items()}


class FakeTask:
    def __init__(self):
        self.calls: list[tuple] = []

    def delay(self, *args):
        self.calls.append(args)


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    fake = FakeRedis()
    for target in (
        "src.accounts.cache.redis_client",
        "src.middleware.redis_client",
        "src.stats.service.redis_client",
    ):
        monkeypatch.setattr(target, fake)
    return fake


@pytest.fixture(autouse=True)
def rate_limit_off(monkeypatch):
    monkeypatch.setattr(rate_limiter, "limit", 1000)
    rate_limiter.hits.clear()



@pytest.fixture(autouse=True)
def task_queue(monkeypatch):
    fake = FakeTask()
    monkeypatch.setattr("src.transactions.router.create_transfer_notifications", fake)
    return fake


@pytest.fixture
def sync_session(monkeypatch):
    sync_engine = create_engine(SYNC_TEST_DATABASE_URL, poolclass=NullPool)
    maker = sessionmaker(sync_engine, expire_on_commit=False)
    monkeypatch.setattr("src.notifications.tasks.SyncSession", maker)
    yield maker
    sync_engine.dispose()


@pytest.fixture
def make_user(client):
    async def _make(username="ivan", name="Иван", surname="Иванов", password="secret123"):
        r = await client.post(
            "/users/register",
            json={
                "username": username,
                "name": name,
                "surname": surname,
                "password": password,
            },
        )
        assert r.status_code == 201, r.text
        r = await client.post(
            "/users/login", json={"username": username, "password": password}
        )
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    return _make


@pytest.fixture
def make_account(client):
    async def _make(headers, deposit=0):
        r = await client.post("/accounts", headers=headers)
        assert r.status_code == 201, r.text
        account = r.json()
        if deposit:
            r = await client.post(
                f"/accounts/{account['id']}/deposit",
                json={"amount": deposit},
                headers=headers,
            )
            assert r.status_code == 200, r.text
        return account

    return _make


@pytest.fixture
def get_balance(client):
    async def _get(headers, account_id):
        r = await client.get(f"/accounts/{account_id}", headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["balance"]

    return _get


@pytest_asyncio.fixture
async def two_users(make_user, make_account):
    h1 = await make_user("ivan", "Иван", "Иванов")
    h2 = await make_user("petr", "Пётр", "Петров")
    acc1 = await make_account(h1, deposit=20000)
    acc2 = await make_account(h2)
    return SimpleNamespace(h1=h1, h2=h2, acc1=acc1, acc2=acc2)
