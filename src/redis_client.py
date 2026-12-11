from redis.asyncio import Redis

from src.config import config

redis_client = Redis.from_url(config.redis_config.REDIS_URL, decode_responses=True)