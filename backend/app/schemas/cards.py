import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.enums import VocabState

RatingName = Literal["again", "hard", "good", "easy"]


class CardCreate(BaseModel):
    segment_id: uuid.UUID
    token_idx: int | None = Field(default=None, ge=0)
    word: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _one_of(self) -> "CardCreate":
        if (self.token_idx is None) == (self.word is None):
            raise ValueError("Pass exactly one of token_idx or word")
        return self


class CardOut(BaseModel):
    id: uuid.UUID
    word: str
    pinyin: str
    definition: str
    sentence: str
    highlight_start: int
    highlight_end: int
    translation: str | None
    clip_id: uuid.UUID | None
    segment_id: uuid.UUID | None
    start_ms: int
    end_ms: int
    audio_url: str | None
    due: datetime
    state: int
    created_at: datetime


class DueCard(CardOut):
    intervals: dict[str, str]


class DueOut(BaseModel):
    due_count: int
    total: int
    cards: list[DueCard]


class ReviewIn(BaseModel):
    rating: RatingName | Literal[1, 2, 3, 4]
    duration_ms: int | None = Field(default=None, ge=0, le=3_600_000)


class ReviewOut(BaseModel):
    card: CardOut
    rating: int
    next_due: datetime


class VocabOut(BaseModel):
    word: str
    state: VocabState
    hsk_level: int | None
    updated_at: datetime


class VocabPatch(BaseModel):
    state: VocabState


class VocabBulk(BaseModel):
    state: VocabState = VocabState.known
    hsk_max_level: int | None = Field(default=None, ge=1, le=7)
    words: list[str] | None = Field(default=None, max_length=5000)

    @model_validator(mode="after")
    def _one_of(self) -> "VocabBulk":
        if (self.hsk_max_level is None) == (self.words is None):
            raise ValueError("Pass exactly one of hsk_max_level or words")
        return self


class VocabBulkOut(BaseModel):
    updated: int
