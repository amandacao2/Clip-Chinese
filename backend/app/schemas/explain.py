import uuid
from typing import Literal

from pydantic import BaseModel


class Citation(BaseModel):
    n: int
    kind: Literal["grammar", "sentence"]
    title: str
    snippet: str
    slug: str | None = None
    segment_id: uuid.UUID | None = None
    clip_id: uuid.UUID | None = None
    start_ms: int | None = None


class ExplanationOut(BaseModel):
    segment_id: uuid.UUID
    sentence: str
    model: str
    grounded: bool
    body: str
    citations: list[Citation]
    cached: bool
