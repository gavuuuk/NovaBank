import logging

from redis import RedisError

from src.redis_client import redis_client

logger = logging.getLogger(__name__)

STATS_KEY = "stats:requests"


async def record_request(endpoint: str, status_code: int, elapsed_ms: float) -> None:
    try:
        await redis_client.hincrby(STATS_KEY, "total", 1)
        await redis_client.hincrbyfloat(STATS_KEY, "time_ms", elapsed_ms)
        await redis_client.hincrby(STATS_KEY, f"status:{status_code}", 1)
        await redis_client.hincrby(STATS_KEY, f"endpoint:{endpoint}", 1)
    except RedisError:
        logger.warning("Redis unavailable, request statistics were not recorded")


async def get_stats() -> dict:
    raw = await redis_client.hgetall(STATS_KEY)
    total = int(raw.get("total", 0))
    time_ms = float(raw.get("time_ms", 0))

    by_status = {
        key.removeprefix("status:"): int(value)
        for key, value in raw.items()
        if key.startswith("status:")
    }
    by_endpoint = {
        key.removeprefix("endpoint:"): int(value)
        for key, value in raw.items()
        if key.startswith("endpoint:")
    }
    return {
        "total_requests": total,
        "average_time_ms": round(time_ms / total, 2) if total else 0.0,
        "by_status": dict(sorted(by_status.items())),
        "by_endpoint": dict(
            sorted(by_endpoint.items(), key=lambda item: item[1], reverse=True)
        ),
    }