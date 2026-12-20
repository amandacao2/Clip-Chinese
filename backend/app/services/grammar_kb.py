"""Grammar knowledge base: parse markdown, chunk, embed and store."""

import hashlib
import importlib.resources
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import GrammarChunk, GrammarPoint
from app.providers.embeddings import EmbeddingProvider
from app.services.nlp import Segmenter

log = get_logger(__name__)


@dataclass
class KbPoint:
    slug: str
    title: str
    level: str
    pattern: str
    markers: list[str]
    tags: list[str]
    sections: dict[str, str]
    body: str
    content_hash: str = ""


@dataclass
class KbChunk:
    ord: int
    heading: str
    content: str
    extra_terms: list[str] = field(default_factory=list)


def kb_dir() -> Path:
    return Path(str(importlib.resources.files("app.resources") / "grammar_kb"))


def parse_point(text: str) -> KbPoint:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, flags=re.DOTALL)
    if not m:
        raise ValueError("missing front matter")
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    body = m.group(2).strip()
    sections: dict[str, str] = {}
    for part in re.split(r"^## ", body, flags=re.MULTILINE):
        if not part.strip():
            continue
        heading, _, content = part.partition("\n")
        sections[heading.strip()] = content.strip()
    for required in ("slug", "title", "level", "pattern"):
        if not meta.get(required):
            raise ValueError(f"missing {required}")
    for required in ("Meaning", "Examples", "Common mistakes"):
        if required not in sections:
            raise ValueError(f"{meta['slug']}: missing section {required}")
    return KbPoint(
        slug=meta["slug"],
        title=meta["title"],
        level=meta["level"],
        pattern=meta["pattern"],
        markers=[x.strip() for x in meta.get("markers", "").split(",") if x.strip()],
        tags=[x.strip() for x in meta.get("tags", "").split(",") if x.strip()],
        sections=sections,
        body=body,
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
    )


def load_kb(directory: Path | None = None) -> list[KbPoint]:
    d = directory or kb_dir()
    points = [parse_point(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.md"))]
    slugs = [p.slug for p in points]
    if len(slugs) != len(set(slugs)):
        raise ValueError("duplicate grammar slugs")
    return points


def chunk_point(p: KbPoint) -> list[KbChunk]:
    """One chunk per section, each prefixed with the title and pattern so it stands alone."""
    head = f"{p.title}\nPattern: {p.pattern}\nLevel: {p.level}"
    return [
        KbChunk(i, heading, f"{head}\n\n## {heading}\n{content}", p.markers)
        for i, (heading, content) in enumerate(p.sections.items())
    ]


def marker_regex(marker: str) -> re.Pattern[str]:
    """`越…越` -> 越.{0,12}?越 ; plain markers match literally."""
    parts = [re.escape(x) for x in marker.split("…")]
    return re.compile(".{0,12}?".join(parts), flags=re.IGNORECASE)


async def seed_grammar(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    segmenter: Segmenter,
    points: list[KbPoint] | None = None,
    force: bool = False,
) -> int:
    """Upsert the KB. Points whose content and embedding model are unchanged are skipped."""
    points = points if points is not None else load_kb()
    existing = {p.slug: p for p in (await session.execute(select(GrammarPoint))).scalars()}
    changed = 0
    for kp in points:
        row = existing.pop(kp.slug, None)
        if (
            row is not None
            and not force
            and row.content_hash == kp.content_hash
            and row.embedding_model == embedder.name
        ):
            continue
        if row is None:
            row = GrammarPoint(slug=kp.slug)
            session.add(row)
        row.title, row.level, row.pattern = kp.title, kp.level, kp.pattern
        row.tags, row.body, row.markers = kp.tags, kp.body, kp.markers
        row.content_hash, row.embedding_model = kp.content_hash, embedder.name
        await session.flush()
        await session.execute(delete(GrammarChunk).where(GrammarChunk.point_id == row.id))
        chunks = chunk_point(kp)
        vectors = await embedder.embed([c.content for c in chunks])
        for c, vec in zip(chunks, vectors, strict=True):
            words = [t.word for t in segmenter.tokenize(c.content) if t.is_word]
            session.add(
                GrammarChunk(
                    point_id=row.id,
                    ord=c.ord,
                    heading=c.heading,
                    content=c.content,
                    tokens_text=" ".join([*words, *c.extra_terms]).lower(),
                    embedding=vec,
                )
            )
        changed += 1
    for stale in existing.values():
        await session.delete(stale)
    await session.commit()
    log.info("grammar_seeded", points=len(points), changed=changed, removed=len(existing))
    return changed
