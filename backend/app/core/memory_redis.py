"""Redis connection, or a stand-in inside this process for `memory://` (used by app.local)."""

from functools import lru_cache
from typing import Any

from arq.connections import ArqRedis

MEMORY_URL = "memory://"


@lru_cache
def _memory_class() -> Any:
    from fakeredis import FakeAsyncRedis

    class MemoryRedis(FakeAsyncRedis, ArqRedis):  # type: ignore[misc]
        """arq's queue methods on top of an in-memory Redis."""

        def __init__(self, **kwargs: Any) -> None:
            ArqRedis.__init__(self)  # arq's own attributes
            FakeAsyncRedis.__init__(self, **kwargs)

    return MemoryRedis


@lru_cache
def _memory_server() -> Any:
    from fakeredis import FakeServer

    return FakeServer()


def make_redis(url: str) -> ArqRedis:
    """Connected lazily, so the api starts (and reports not-ready) while Redis is down."""
    redis: ArqRedis
    if url == MEMORY_URL:
        redis = _memory_class()(server=_memory_server())
    else:
        redis = ArqRedis.from_url(url)
    return redis
