from celery import Celery

from src.config import config

celery = Celery(
    "novabank",
    broker=config.redis_config.REDIS_URL,
    backend=config.redis_config.REDIS_URL,
    include=["src.notifications.tasks"],
)