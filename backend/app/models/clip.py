import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk
from app.models.enums import ClipStage, ClipStatus, SegmentSource

EMBEDDING_DIM = 1024


class Clip(UUIDPk, Timestamps, Base):
    __tablename__ = "clips"
    __table_args__ = (Index("ix_clips_user_created", "user_id", "created_at", "id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(255))
    emoji: Mapped[str | None] = mapped_column(String(32))
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    media_key: Mapped[str] = mapped_column(String(512))
    audio_key: Mapped[str | None] = mapped_column(String(512))
    has_video: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[ClipStatus] = mapped_column(
        Enum(ClipStatus, name="clip_status"), default=ClipStatus.queued
    )
    stage: Mapped[ClipStage] = mapped_column(
        Enum(ClipStage, name="clip_stage"), default=ClipStage.queued
    )
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    segments: Mapped[list["Segment"]] = relationship(
        back_populates="clip", order_by="Segment.idx", cascade="all, delete-orphan"
    )


class Job(UUIDPk, Timestamps, Base):
    """One processing attempt for a clip; idempotency_key dedupes enqueues."""

    __tablename__ = "jobs"

    clip_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clips.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class Segment(UUIDPk, Timestamps, Base):
    __tablename__ = "segments"
    __table_args__ = (
        UniqueConstraint("clip_id", "idx"),
        Index("ix_segments_user", "user_id"),
        Index("ix_segments_text_hash", "user_id", "text_hash"),
        Index("ix_segments_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_segments_text_trgm",
            "text",
            postgresql_using="gin",
            postgresql_ops={"text": "gin_trgm_ops"},
        ),
        Index(
            "ix_segments_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    clip_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clips.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    idx: Mapped[int] = mapped_column(Integer)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[SegmentSource] = mapped_column(Enum(SegmentSource, name="segment_source"))
    confidence: Mapped[float] = mapped_column(Float)
    asr_text: Mapped[str | None] = mapped_column(Text)
    asr_confidence: Mapped[float | None] = mapped_column(Float)
    ocr_text: Mapped[str | None] = mapped_column(Text)
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    text_hash: Mapped[str] = mapped_column(String(64))
    translation: Mapped[str | None] = mapped_column(Text)
    tokens_text: Mapped[str] = mapped_column(Text, default="")
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', coalesce(tokens_text, ''))", persisted=True)
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    clip: Mapped[Clip] = relationship(back_populates="segments")
    tokens: Mapped[list["Token"]] = relationship(
        order_by="Token.idx", cascade="all, delete-orphan", passive_deletes=True
    )


class Token(UUIDPk, Base):
    __tablename__ = "tokens"
    __table_args__ = (
        UniqueConstraint("segment_id", "idx"),
        Index("ix_tokens_word", "word"),
    )

    segment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"))
    idx: Mapped[int] = mapped_column(Integer)
    word: Mapped[str] = mapped_column(String(64))
    pinyin: Mapped[str] = mapped_column(String(255), default="")
    definition: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_word: Mapped[bool] = mapped_column(Boolean, default=True)
    char_start: Mapped[int] = mapped_column(Integer)
