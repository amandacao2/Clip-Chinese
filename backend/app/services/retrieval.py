"""Hybrid retrieval over the grammar KB and the user's own sentences.

Candidates come from four retrievers, fused with reciprocal-rank fusion (RRF):

1. dense: pgvector cosine over chunk embeddings (HNSW)
2. full-text: Postgres tsvector over jieba-segmented chunk text
3. trigram: pg_trgm word similarity between the sentence and chunk text
4. pattern markers: each grammar point's surface markers (把, 越…越, 不是…吗) matched
   as regexes against the sentence

The fused candidates are then reranked at grammar-point level with a weighted score
(dense similarity, marker specificity, lexical rank) and filtered by a minimum score, so
that a sentence with no relevant grammar returns nothing instead of noise.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Clip, GrammarChunk, GrammarPoint, Segment
from app.providers.embeddings import EmbeddingProvider
from app.services.grammar_kb import marker_regex
from app.services.nlp import Segmenter

RRF_K = 60
CANDIDATES = 20


@dataclass
class GrammarHit:
    point_id: uuid.UUID
    slug: str
    title: str
    pattern: str
    level: str
    chunk_id: uuid.UUID
    heading: str
    content: str
    score: float
    dense: float
    marker: str | None
    signals: dict[str, int] = field(default_factory=dict)


@dataclass
class SentenceHit:
    segment_id: uuid.UUID
    clip_id: uuid.UUID
    clip_title: str
    text: str
    translation: str | None
    start_ms: int
    score: float


def tsquery_terms(segmenter: Segmenter, sentence: str) -> str:
    words = {t.word.lower() for t in segmenter.tokenize(sentence) if t.is_word}
    safe = [w.replace("'", "") for w in words if w.replace("'", "")]
    return " | ".join(f"'{w}'" for w in sorted(safe))


def _rrf(ranks: dict[str, int]) -> float:
    return sum(1.0 / (RRF_K + r) for r in ranks.values())


class Retriever:
    def __init__(
        self,
        session: AsyncSession,
        embedder: EmbeddingProvider,
        segmenter: Segmenter,
        min_score: float = 0.3,
        min_dense: float = 0.6,
    ) -> None:
        self.s = session
        self.embedder = embedder
        self.segmenter = segmenter
        self.min_score = min_score
        self.min_dense = min_dense

    def markers_in(self, sentence: str, markers: list[str]) -> tuple[str, float] | None:
        """Best (most specific) marker present. Single-character markers must be a whole
        token (so 是 does not fire inside 但是), longer ones may match anywhere."""
        words = [t.word for t in self.segmenter.tokenize(sentence)]
        best: tuple[str, float] | None = None
        for m in markers:
            if "…" in m or len(m) > 1:
                hit = bool(marker_regex(m).search(sentence))
            else:
                hit = m in words
            if hit:
                spec = min(1.0, 0.35 + 0.15 * len(m.replace("…", "")) + 0.2 * m.count("…"))
                if best is None or spec > best[1]:
                    best = (m, spec)
        return best

    async def grammar(
        self, sentence: str, k: int = 4, query_vec: list[float] | None = None
    ) -> list[GrammarHit]:
        qvec = query_vec or (await self.embedder.embed([sentence]))[0]
        ranks: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)  # chunk -> retriever -> rank
        dense: dict[uuid.UUID, float] = {}

        distance = GrammarChunk.embedding.cosine_distance(qvec)
        rows = await self.s.execute(
            select(GrammarChunk.id, (1 - distance).label("sim"))
            .where(GrammarChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(CANDIDATES)
        )
        for r, (cid, sim) in enumerate(rows.all(), 1):
            ranks[cid]["dense"] = r
            dense[cid] = float(sim)

        terms = tsquery_terms(self.segmenter, sentence)
        if terms:
            q = func.to_tsquery("simple", terms)
            rows = await self.s.execute(
                select(GrammarChunk.id)
                .where(GrammarChunk.tsv.op("@@")(q))
                .order_by(func.ts_rank_cd(GrammarChunk.tsv, q).desc())
                .limit(CANDIDATES)
            )
            for r, (cid,) in enumerate(rows.all(), 1):
                ranks[cid]["fts"] = r

        trgm = func.word_similarity(literal(sentence), GrammarChunk.content)
        rows = await self.s.execute(
            select(GrammarChunk.id).where(trgm > 0.2).order_by(trgm.desc()).limit(CANDIDATES)
        )
        for r, (cid,) in enumerate(rows.all(), 1):
            ranks[cid]["trigram"] = r

        # Pattern markers, scored by specificity (longer / multi-part markers first).
        points = list((await self.s.execute(select(GrammarPoint))).scalars())
        marker_hits: dict[uuid.UUID, tuple[str, float]] = {}
        for p in points:
            best = self.markers_in(sentence, p.markers)
            if best:
                marker_hits[p.id] = best

        chunk_rows = (
            await self.s.execute(
                select(GrammarChunk, GrammarPoint)
                .join(GrammarPoint, GrammarChunk.point_id == GrammarPoint.id)
                .where(
                    (GrammarChunk.id.in_(list(ranks)))
                    | (GrammarChunk.point_id.in_(list(marker_hits)))
                )
            )
        ).all()
        if not chunk_rows:
            return []

        missing = [c.id for c, _ in chunk_rows if c.id not in dense and c.embedding is not None]
        if missing:
            sims = await self.s.execute(
                select(GrammarChunk.id, 1 - GrammarChunk.embedding.cosine_distance(qvec)).where(
                    GrammarChunk.id.in_(missing)
                )
            )
            dense.update({cid: float(sim) for cid, sim in sims.all()})

        marker_rank = {
            pid: r for r, pid in enumerate(sorted(marker_hits, key=lambda p: -marker_hits[p][1]), 1)
        }
        by_point: dict[uuid.UUID, GrammarHit] = {}
        for chunk, point in chunk_rows:
            sig = dict(ranks.get(chunk.id, {}))
            if point.id in marker_rank:
                sig["marker"] = marker_rank[point.id]
            rrf = _rrf(sig)
            marker = marker_hits.get(point.id)
            lexical = 1.0 / sig["fts"] if "fts" in sig else 0.0
            d = dense.get(chunk.id, 0.0)
            score = 0.45 * max(d, 0.0) + 0.4 * (marker[1] if marker else 0.0) + 0.15 * lexical
            score += rrf  # small tie-breaker that rewards agreement between retrievers
            # Prefer the "Meaning" chunk of a point when scores are close.
            if chunk.heading == "Meaning":
                score += 0.01
            hit = GrammarHit(
                point.id,
                point.slug,
                point.title,
                point.pattern,
                point.level,
                chunk.id,
                chunk.heading,
                chunk.content,
                round(score, 4),
                round(d, 4),
                marker[0] if marker else None,
                sig,
            )
            if point.id not in by_point or hit.score > by_point[point.id].score:
                by_point[point.id] = hit
        ranked = sorted(by_point.values(), key=lambda h: -h.score)
        relevant = [
            h
            for h in ranked
            if (h.marker is not None and h.score >= self.min_score) or h.dense >= self.min_dense
        ]
        return relevant[:k]

    async def similar_sentences(
        self,
        user_id: uuid.UUID,
        sentence: str,
        k: int = 3,
        exclude: uuid.UUID | None = None,
        min_sim: float = 0.35,
        query_vec: list[float] | None = None,
    ) -> list[SentenceHit]:
        """Hybrid search over the user's own sentences (dense + full-text, RRF)."""
        qvec = query_vec or (await self.embedder.embed([sentence]))[0]
        base = (
            select(Segment, Clip.title)
            .join(Clip, Segment.clip_id == Clip.id)
            .where(Segment.user_id == user_id)
        )
        if exclude is not None:
            base = base.where(Segment.id != exclude)
        distance = Segment.embedding.cosine_distance(qvec)
        dense_rows = (
            await self.s.execute(
                base.add_columns((1 - distance).label("sim"))
                .where(Segment.embedding.is_not(None))
                .order_by(distance)
                .limit(CANDIDATES)
            )
        ).all()
        scores: dict[uuid.UUID, float] = defaultdict(float)
        found: dict[uuid.UUID, tuple[Segment, str, float]] = {}
        for r, (seg, title, sim) in enumerate(dense_rows, 1):
            if float(sim) < min_sim:
                continue
            scores[seg.id] += 1.0 / (RRF_K + r) + float(sim)
            found[seg.id] = (seg, title, float(sim))
        terms = tsquery_terms(self.segmenter, sentence)
        if terms:
            q = func.to_tsquery("simple", terms)
            fts_rows = (
                await self.s.execute(
                    base.where(Segment.tsv.op("@@")(q))
                    .order_by(func.ts_rank_cd(Segment.tsv, q).desc())
                    .limit(CANDIDATES)
                )
            ).all()
            for r, (seg, _title) in enumerate(fts_rows, 1):
                if seg.id in found:
                    scores[seg.id] += 1.0 / (RRF_K + r)
        ranked = sorted(found, key=lambda i: -scores[i])[:k]
        return [
            SentenceHit(
                seg.id,
                seg.clip_id,
                title,
                seg.text,
                seg.translation,
                seg.start_ms,
                round(scores[seg.id], 4),
            )
            for seg, title, _ in (found[i] for i in ranked)
        ]
