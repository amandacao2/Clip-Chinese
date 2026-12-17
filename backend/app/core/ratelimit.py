"""Fixed-window rate limiter backed by Redis."""

from dataclasses import dataclass

from redis.asyncio import Redis

from app.core.errors import RateLimitedError


@dataclass(frozen=True)
class Limit:
    count: int
    window_s: int

    @classmethod
    def parse(cls, spec: str) -> "Limit":
        count, _, window = spec.partition("/")
        return cls(int(count), int(window or 60))


async def hit(redis: Redis, key: str, limit: Limit) -> None:
    """Count one hit for `key`; raise 429 when the window's budget is spent."""
    rkey = f"rl:{key}"
    pipe = redis.pipeline()
    pipe.incr(rkey)
    pipe.expire(rkey, limit.window_s, nx=True)
    pipe.ttl(rkey)
    count, _, ttl = await pipe.execute()
    if int(count) > limit.count:
        retry = max(int(ttl), 1)
        raise RateLimitedError(
            f"Too many requests; retry in {retry}s",
            headers={"Retry-After": str(retry)},
        )
