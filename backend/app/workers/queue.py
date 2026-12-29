"""Enqueueing helpers shared by the api and workers."""

import uuid

from arq.connections import ArqRedis
from arq.constants import in_progress_key_prefix, job_key_prefix, result_key_prefix

QUEUE_NAME = "arq:queue"
PROCESS_CLIP = "process_clip"
REANALYZE_SEGMENT = "reanalyze_segment"
TRANSLATE_CLIP = "translate_clip"


def clip_job_key(clip_id: uuid.UUID, attempt: int) -> str:
    return f"clip:{clip_id}:{attempt}"


async def enqueue_clip(redis: ArqRedis, clip_id: uuid.UUID, attempt: int) -> str:
    """Enqueue processing; the arq job id doubles as idempotency key so repeats are no-ops."""
    key = clip_job_key(clip_id, attempt)
    await redis.enqueue_job(PROCESS_CLIP, str(clip_id), key, _job_id=key)
    return key


async def requeue_clip(redis: ArqRedis, clip_id: uuid.UUID, attempt: int) -> bool:
    """Enqueue a clip still marked `queued`; False if its job is already waiting.

    arq drops a job that waited over a day ("job expired") but keeps that outcome for
    `keep_result` seconds, and ignores new jobs with the same id until then. The clip never
    ran, so the outcome is cleared first.
    """
    key = clip_job_key(clip_id, attempt)
    await redis.delete(result_key_prefix + key)
    return await redis.enqueue_job(PROCESS_CLIP, str(clip_id), key, _job_id=key) is not None


async def enqueue_translation(redis: ArqRedis, clip_id: uuid.UUID, *, again: bool = True) -> bool:
    """Queue the translation of a clip's untranslated lines, unless it is already queued.

    With again=False, a clip whose last try ended less than `keep_result` ago is left alone.
    """
    key = f"translate:{clip_id}"
    if again:
        await redis.delete(result_key_prefix + key)
    return await redis.enqueue_job(TRANSLATE_CLIP, str(clip_id), _job_id=key) is not None


async def has_live_job(redis: ArqRedis, clip_id: uuid.UUID, attempt: int) -> bool:
    """Whether the clip's job is waiting, running or due for a retry."""
    key = clip_job_key(clip_id, attempt)
    return bool(await redis.exists(job_key_prefix + key, in_progress_key_prefix + key))


async def queue_depth(redis: ArqRedis) -> int:
    return int(await redis.zcard(QUEUE_NAME))


async def enqueue_segment(redis: ArqRedis, segment_id: uuid.UUID, text_hash: str) -> str:
    key = f"segment:{segment_id}:{text_hash[:12]}:{uuid.uuid4().hex[:8]}"
    await redis.enqueue_job(REANALYZE_SEGMENT, str(segment_id), _job_id=key)
    return key
