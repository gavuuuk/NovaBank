import json
import logging

from redis import RedisError

from src.redis_client import redis_client

from .schema import AccountRead

logger = logging.getLogger(__name__)

ACCOUNTS_TTL = 60


def accounts_key(user_id: int) -> str:
    return f"accounts:{user_id}"


async def get_cached_accounts(user_id: int) -> list[dict] | None:
    try:
        data = await redis_client.get(accounts_key(user_id))
    except RedisError:
        logger.warning("Redis unavailable, skipping cache read")
        return None
    return None if data is None else json.loads(data)


async def set_cached_accounts(user_id: int, accounts: list[AccountRead]) -> None:
    payload = json.dumps([a.model_dump(mode="json") for a in accounts])
    try:
        await redis_client.set(accounts_key(user_id), payload, ex=ACCOUNTS_TTL)
    except RedisError:
        logger.warning("Redis unavailable, skipping cache write")


async def invalidate_accounts(*user_ids: int) -> None:
    keys = [accounts_key(uid) for uid in set(user_ids)]
    if not keys:
        return
    try:
        await redis_client.delete(*keys)
    except RedisError:
        logger.warning("Redis unavailable, cache was not invalidated")