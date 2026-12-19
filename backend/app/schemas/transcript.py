import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import SegmentSource, VocabState


class TokenOut(BaseModel):
    idx: int
    word: str
    display: str
    pinyin: str
    hsk_level: int | None
    is_word: bool
    char_start: int
    definition: str = ""
    vocab_state: VocabState = VocabState.unknown


class SegmentOut(BaseModel):
    id: uuid.UUID
    idx: int
    start_ms: int
    end_ms: int
    text: str
    display_text: str
    source: SegmentSource
    confidence: float
    asr_text: str | None
    ocr_text: str | None
    translation: str | None
    analyzed: bool
    tokens: list[TokenOut]


class TranscriptOut(BaseModel):
    clip_id: uuid.UUID
    script: str
    segments: list[SegmentOut]


class SegmentPatch(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class SegmentEdited(BaseModel):
    id: uuid.UUID
    text: str
    source: SegmentSource
    reanalysis_job: str
    updated_at: datetime


class WordStat(BaseModel):
    word: str
    pinyin: str
    definition: str
    hsk_level: int | None
    count: int
    score: float


class ClipAnalysis(BaseModel):
    clip_id: uuid.UUID
    total_words: int
    unique_words: int
    known_pct: float
    hsk_distribution: dict[str, int]
    top_unknown: list[WordStat]


class DictionaryOut(BaseModel):
    word: str
    hsk_level: int | None
    vocab_state: VocabState
    entries: list[dict[str, object]]
