"""Enqueueing helpers shared by the api and workers."""

import uuid

from arq.connections import ArqRedis

QUEUE_NAME = "arq:queue"
PROCESS_CLIP = "process_clip"
REANALYZE_SEGMENT = "reanalyze_segment"


def clip_job_key(clip_id: uuid.UUID, attempt: int) -> str:
    return f"clip:{clip_id}:{attempt}"


async def enqueue_clip(redis: ArqRedis, clip_id: uuid.UUID, attempt: int) -> str:
    """Enqueue processing; the arq job id doubles as idempotency key so repeats are no-ops."""
    key = clip_job_key(clip_id, attempt)
    await redis.enqueue_job(PROCESS_CLIP, str(clip_id), key, _job_id=key)
    return key


async def queue_depth(redis: ArqRedis) -> int:
    return int(await redis.zcard(QUEUE_NAME))


async def enqueue_segment(redis: ArqRedis, segment_id: uuid.UUID, text_hash: str) -> str:
    key = f"segment:{segment_id}:{text_hash[:12]}:{uuid.uuid4().hex[:8]}"
    await redis.enqueue_job(REANALYZE_SEGMENT, str(segment_id), _job_id=key)
    return key
