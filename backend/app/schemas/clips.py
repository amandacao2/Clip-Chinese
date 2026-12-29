import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.models.enums import ClipStage, ClipStatus
from app.schemas.common import ApiModel


class ClipOut(ApiModel):
    id: uuid.UUID
    title: str
    emoji: str | None
    original_filename: str
    content_type: str
    size_bytes: int
    status: ClipStatus
    stage: ClipStage
    progress: float
    error: str | None
    attempts: int
    duration_ms: int | None
    has_video: bool
    stats: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class ClipDetail(ClipOut):
    media_url: str | None = None
    audio_url: str | None = None


class JobOut(BaseModel):
    id: str
    status: str


class ClipAccepted(BaseModel):
    clip: ClipOut
    job: JobOut
    # Every clip the request queued: two when a large upload was split, `clip` being the first.
    clips: list[ClipOut]
