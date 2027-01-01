from functools import lru_cache

from redis import Redis
from rq import Queue

from .config import get_settings


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=False)


@lru_cache
def get_queue() -> Queue:
    return Queue("qijian-search", connection=get_redis(), default_timeout=get_settings().job_timeout_seconds)
