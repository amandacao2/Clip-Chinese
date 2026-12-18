"""Unauthenticated operational endpoints consumed by autoscalers (not exposed via ingress)."""

from fastapi import APIRouter

from app.api.deps import StateDep
from app.core.metrics import QUEUE_DEPTH
from app.workers.queue import queue_depth

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


@router.get("/queue")
async def queue(state: StateDep) -> dict[str, int]:
    depth = await queue_depth(state.redis)
    QUEUE_DEPTH.set(depth)
    return {"depth": depth}
