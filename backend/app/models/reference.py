"""Reference data: dictionary, HSK list, grammar knowledge base."""

import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Timestamps, UUIDPk
from app.models.clip import EMBEDDING_DIM


class DictionaryEntry(Base):
    __tablename__ = "dictionary_entries"
    __table_args__ = (
        Index("ix_dict_simplified", "simplified"),
        Index("ix_dict_traditional", "traditional"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    simplified: Mapped[str] = mapped_column(String(64))
    traditional: Mapped[str] = mapped_column(String(64))
    pinyin: Mapped[str] = mapped_column(String(255))
    definitions: Mapped[list[str]] = mapped_column(JSONB)


class HskWord(Base):
    __tablename__ = "hsk_words"

    word: Mapped[str] = mapped_column(String(64), primary_key=True)
    level: Mapped[int] = mapped_column(SmallInteger, index=True)
    pinyin: Mapped[str] = mapped_column(String(255), default="")


class GrammarPoint(UUIDPk, Timestamps, Base):
    __tablename__ = "grammar_points"

    slug: Mapped[str] = mapped_column(String(128), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    level: Mapped[str] = mapped_column(String(16))
    pattern: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list)
    body: Mapped[str] = mapped_column(Text)
    markers: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding_model: Mapped[str] = mapped_column(String(128), default="")


class GrammarChunk(UUIDPk, Base):
    __tablename__ = "grammar_chunks"
    __table_args__ = (
        Index("ix_grammar_chunks_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_grammar_chunks_trgm",
            "content",
            postgresql_using="gin",
            postgresql_ops={"content": "gin_trgm_ops"},
        ),
        Index(
            "ix_grammar_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    point_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("grammar_points.id", ondelete="CASCADE"), index=True
    )
    ord: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    tokens_text: Mapped[str] = mapped_column(Text, default="")
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('simple', coalesce(tokens_text, ''))", persisted=True)
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
