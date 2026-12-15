import asyncio
import datetime
import logging

from httpx import ASGITransport, AsyncClient

from src.main import app
from src.middleware import rate_limiter
from src.notifications.tasks import create_transfer_notifications

USER = {
    "username": "ivan",
    "name": "Иван",
    "surname": "Иванов",
    "password": "secret123",
}


def transfer_body(u, amount, description=None):
    body = {
        "from_account_id": u.acc1["id"],
        "to_account_number": u.acc2["number"],
        "amount": amount,
    }
    if description:
        body["description"] = description
    return body


async def test_register_login_me(client):
    r = await client.post("/users/register", json=USER)
    assert r.status_code == 201
    assert "password" not in r.json()

    r = await client.post(
        "/users/login", json={"username": "ivan", "password": "secret123"}
    )
    assert r.status_code == 200
    token = r.json()["access_token"]

    r = await client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["username"] == "ivan"


async def test_register_duplicate_username(client):
    await client.post("/users/register", json=USER)
    r = await client.post("/users/register", json=USER)
    assert r.status_code == 409


async def test_login_wrong_password(client):
    await client.post("/users/register", json=USER)
    r = await client.post(
        "/users/login", json={"username": "ivan", "password": "wrong-password"}
    )
    assert r.status_code == 401


async def test_me_without_token(client):
    r = await client.get("/users/me")
    assert r.status_code in (401, 403)


async def test_create_account_and_deposit(client, make_user):
    headers = await make_user()

    r = await client.post("/accounts", headers=headers)
    assert r.status_code == 201
    account = r.json()
    assert len(account["number"]) == 16 and account["number"].isdigit()
    assert account["balance"] == 0

    r = await client.post(
        f"/accounts/{account['id']}/deposit", json={"amount": 15000}, headers=headers
    )
    assert r.status_code == 200
    assert r.json()["balance"] == 15000

    r = await client.get("/accounts", headers=headers)
    assert [a["balance"] for a in r.json()] == [15000]


async def test_deposit_invalid_amount(client, make_user, make_account):
    headers = await make_user()
    account = await make_account(headers)
    for amount in (0, -5):
        r = await client.post(
            f"/accounts/{account['id']}/deposit", json={"amount": amount}, headers=headers
        )
        assert r.status_code == 422


async def test_transfer_ok(client, two_users, get_balance):
    u = two_users 
    r = await client.post(
        "/transactions/transfer", json=transfer_body(u, 7000), headers=u.h1
    )
    assert r.status_code == 201
    assert r.json()["type"] == "transfer"
    assert await get_balance(u.h1, u.acc1["id"]) == 13000
    assert await get_balance(u.h2, u.acc2["id"]) == 7000


async def test_transfer_insufficient_funds(client, two_users, get_balance):
    u = two_users
    r = await client.post(
        "/transactions/transfer", json=transfer_body(u, 20001), headers=u.h1
    )
    assert r.status_code == 400
    assert await get_balance(u.h1, u.acc1["id"]) == 20000
    assert await get_balance(u.h2, u.acc2["id"]) == 0


async def test_transfer_from_foreign_account(client, two_users, get_balance):
    u = two_users
    r = await client.post(
        "/transactions/transfer", json=transfer_body(u, 100), headers=u.h2
    )
    assert r.status_code == 404
    assert await get_balance(u.h1, u.acc1["id"]) == 20000


async def test_parallel_transfers_cannot_overdraw(client, two_users, get_balance):
    u = two_users 
    responses = await asyncio.gather(
        *[
            client.post(
                "/transactions/transfer", json=transfer_body(u, 15000), headers=u.h1
            )
            for _ in range(5)
        ]
    )
    assert sorted(r.status_code for r in responses) == [201, 400, 400, 400, 400]
    assert await get_balance(u.h1, u.acc1["id"]) == 5000
    assert await get_balance(u.h2, u.acc2["id"]) == 15000


async def test_history_filters_and_isolation(client, two_users, make_user):
    u = two_users 
    r = await client.post(
        "/transactions/transfer",
        json=transfer_body(u, 3000, "За обед"),
        headers=u.h1,
    )
    assert r.status_code == 201

    def get(params, headers):
        return client.get("/transactions", params=params, headers=headers)

    assert len((await get({}, u.h1)).json()) == 2
    assert len((await get({"type": "deposit"}, u.h1)).json()) == 1
    assert len((await get({"type": "transfer"}, u.h1)).json()) == 1

    today = datetime.datetime.now(datetime.UTC).date()
    tomorrow = today + datetime.timedelta(days=1)
    assert len((await get({"date_from": str(today)}, u.h1)).json()) == 2
    assert (await get({"date_from": str(tomorrow)}, u.h1)).json() == []

    assert len((await get({}, u.h2)).json()) == 1
    stranger = await make_user("anna", "Анна", "Петрова")
    assert (await get({}, stranger)).json() == []


async def test_search_transactions_and_users(client, two_users):
    u = two_users
    await client.post(
        "/transactions/transfer",
        json=transfer_body(u, 3000, "За обед"),
        headers=u.h1,
    )

    r = await client.get("/transactions/search", params={"q": "ОБЕД"}, headers=u.h1)
    assert [t["description"] for t in r.json()] == ["За обед"]
    r = await client.get("/transactions/search", params={"q": "%"}, headers=u.h1)
    assert r.json() == []
    r = await client.get("/users/search", params={"q": "ПЕТР"}, headers=u.h1)
    assert [x["username"] for x in r.json()] == ["petr"]


async def test_accounts_list_is_cached_and_invalidated(client, two_users, fake_redis):
    u = two_users
    r = await client.get("/accounts", headers=u.h1)
    assert r.status_code == 200
    assert len(fake_redis.data) == 1
    assert list(fake_redis.ttl.values()) == [60]

    await client.post(
        f"/accounts/{u.acc1['id']}/deposit", json={"amount": 1000}, headers=u.h1
    )
    assert fake_redis.data == {}
    r = await client.get("/accounts", headers=u.h1)
    assert r.json()[0]["balance"] == 21000


async def test_task_creates_notifications(client, two_users, sync_session, task_queue):
    u = two_users
    r = await client.post(
        "/transactions/transfer", json=transfer_body(u, 7000), headers=u.h1
    )
    tx_id = r.json()["id"]
    assert task_queue.calls == [(tx_id,)]

    create_transfer_notifications(tx_id)

    sender = (await client.get("/notifications", headers=u.h1)).json()
    receiver = (await client.get("/notifications", headers=u.h2)).json()
    assert len(sender) == 1 and len(receiver) == 1
    assert sender[0]["message"].startswith("Вы перевели 70.00 ₽")
    assert receiver[0]["message"].startswith("Вам поступил перевод 70.00 ₽")


async def test_timing_header_and_access_log(client, caplog):
    with caplog.at_level(logging.INFO, logger="novabank.access"):
        r = await client.get("/echo")
    assert float(r.headers["x-process-time-ms"]) >= 0
    assert any("GET /echo" in m and "200" in m for m in caplog.messages)


async def test_maintenance_mode(client, fake_redis):
    fake_redis.data["maintenance"] = "1"
    assert (await client.get("/users/me")).status_code == 503
    assert (await client.get("/echo")).status_code == 200
    del fake_redis.data["maintenance"]
    assert (await client.get("/users/me")).status_code in (401, 403)


async def test_blocked_ip(client, fake_redis):
    fake_redis.sets["blocked_ips"] = {"1.2.3.4"}
    transport = ASGITransport(app=app, client=("1.2.3.4", 12345))
    async with AsyncClient(transport=transport, base_url="http://test") as blocked:
        assert (await blocked.get("/echo")).status_code == 403
    assert (await client.get("/echo")).status_code == 200


async def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(rate_limiter, "limit", 2)
    codes = [(await client.get("/echo")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    await asyncio.sleep(1.1)
    assert (await client.get("/echo")).status_code == 200


async def test_request_statistics(client, make_user):
    headers = await make_user()
    await client.get("/accounts/9999", headers=headers)

    r = await client.get("/stats", headers=headers)
    assert r.status_code == 200
    stats = r.json()
    assert stats["total_requests"] == 3
    assert stats["by_status"]["404"] == 1
    assert stats["by_endpoint"]["GET /accounts/{account_id}"] == 1
    assert stats["average_time_ms"] > 0
