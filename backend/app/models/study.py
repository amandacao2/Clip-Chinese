"""User study data: explanations, cards, reviews, vocabulary."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UUIDPk, utcnow
from app.models.enums import VocabState


class Explanation(UUIDPk, Timestamps, Base):
    __tablename__ = "explanations"
    __table_args__ = (UniqueConstraint("user_id", "sentence_hash", "model"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    sentence_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    body: Mapped[str] = mapped_column(Text)
    grounded: Mapped[bool]
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class Card(UUIDPk, Timestamps, Base):
    __tablename__ = "cards"
    __table_args__ = (
        UniqueConstraint("user_id", "word", "segment_id"),
        Index("ix_cards_user_due", "user_id", "due"),
        Index("ix_cards_user_created", "user_id", "created_at", "id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    word: Mapped[str] = mapped_column(String(64))
    pinyin: Mapped[str] = mapped_column(String(255))
    definition: Mapped[str] = mapped_column(Text)
    sentence: Mapped[str] = mapped_column(Text)
    highlight_start: Mapped[int] = mapped_column(Integer)
    highlight_end: Mapped[int] = mapped_column(Integer)
    translation: Mapped[str | None] = mapped_column(Text)
    segment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("segments.id", ondelete="SET NULL")
    )
    clip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clips.id", ondelete="SET NULL"))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    audio_key: Mapped[str | None] = mapped_column(String(512))
    fsrs: Mapped[dict[str, Any]] = mapped_column(JSONB)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    state: Mapped[int] = mapped_column(SmallInteger, default=1)


class ReviewLog(UUIDPk, Base):
    __tablename__ = "review_logs"

    card_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("cards.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    log: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Vocab(Timestamps, Base):
    __tablename__ = "vocab"
    __table_args__ = (Index("ix_vocab_user_state", "user_id", "state"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    word: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[VocabState] = mapped_column(Enum(VocabState, name="vocab_state"))
    starred: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
