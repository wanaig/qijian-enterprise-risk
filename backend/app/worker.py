from rq import Worker

from .db import init_db
from .redis_client import get_redis


if __name__ == "__main__":
    init_db()
    Worker(["qijian-search"], connection=get_redis()).work(with_scheduler=True)
