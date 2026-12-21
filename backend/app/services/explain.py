"""Grounded grammar explanations (RAG) with per-user caching."""

import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.models import Explanation, Segment, User
from app.providers.embeddings import EmbeddingProvider
from app.providers.llm import LlmProvider
from app.schemas.explain import Citation, ExplanationOut
from app.services.nlp import Segmenter
from app.services.retrieval import GrammarHit, Retriever, SentenceHit
from app.services.transcript import text_hash

log = get_logger(__name__)
NO_SOURCES = "NO_RELEVANT_SOURCES"
NOT_FOUND_BODY = (
    "No grammar note in the knowledge base matches this sentence closely enough to explain "
    "it reliably, so no explanation was generated."
)
SYSTEM = f"""You are a Mandarin Chinese tutor writing for an English-speaking learner.
Explain the grammar of ONE sentence using ONLY the numbered sources provided.
Rules:
- Every claim about grammar must cite a source like [1] or [2]. Never cite a number that
  is not listed.
- Grammar sources are reference notes; sentence sources are the learner's own earlier
  sentences: mention one only when it shows the same pattern.
- If none of the sources explains a grammar point in the sentence, reply exactly
  {NO_SOURCES} and nothing else. Do not use outside knowledge.
- Be concise: at most 4 short bullet points (under 140 words total). Start each bullet with
  the Chinese pattern in the sentence."""


def _format_sources(grammar: list[GrammarHit], sentences: list[SentenceHit]) -> str:
    lines: list[str] = []
    for i, g in enumerate(grammar, 1):
        lines.append(f"[{i}] {g.title}\n{g.content}")
    for j, s in enumerate(sentences, len(grammar) + 1):
        lines.append(f"[{j}] Learner's earlier sentence: {s.text} ({s.translation or ''})")
    return "\n\n".join(lines)


def _citations(grammar: list[GrammarHit], sentences: list[SentenceHit]) -> list[Citation]:
    cites = [
        Citation(n=i, kind="grammar", title=g.title, snippet=g.pattern, slug=g.slug)
        for i, g in enumerate(grammar, 1)
    ]
    cites += [
        Citation(
            n=j,
            kind="sentence",
            title=s.clip_title,
            snippet=s.text,
            segment_id=s.segment_id,
            clip_id=s.clip_id,
            start_ms=s.start_ms,
        )
        for j, s in enumerate(sentences, len(grammar) + 1)
    ]
    return cites


def cited_numbers(body: str) -> set[int]:
    return {int(n) for n in re.findall(r"\[(\d+)\]", body)}


class ExplainService:
    def __init__(
        self,
        session: AsyncSession,
        llm: LlmProvider,
        embedder: EmbeddingProvider | None,
        segmenter: Segmenter,
        min_score: float = 0.3,
        min_dense: float = 0.6,
    ) -> None:
        self.s = session
        self.llm = llm
        self.retriever = Retriever(
            session, embedder or _NullEmbedder(), segmenter, min_score, min_dense
        )
        self.has_embedder = embedder is not None

    async def explain(self, user: User, segment_id: uuid.UUID, refresh: bool) -> ExplanationOut:
        seg = (
            await self.s.execute(
                select(Segment).where(Segment.id == segment_id, Segment.user_id == user.id)
            )
        ).scalar_one_or_none()
        if seg is None:
            raise NotFoundError("Sentence not found")
        if seg.embedding is None and not self.has_embedder:
            raise ConflictError("This sentence is still being analysed; try again shortly")
        h = text_hash(seg.text)
        cached = (
            await self.s.execute(
                select(Explanation).where(
                    Explanation.user_id == user.id,
                    Explanation.sentence_hash == h,
                    Explanation.model == self.llm.name,
                )
            )
        ).scalar_one_or_none()
        if cached is not None and not refresh:
            return ExplanationOut(
                segment_id=seg.id,
                sentence=seg.text,
                model=cached.model,
                grounded=cached.grounded,
                body=cached.body,
                citations=[Citation.model_validate(c) for c in cached.citations],
                cached=True,
            )

        qvec = list(seg.embedding) if seg.embedding is not None else None
        grammar = await self.retriever.grammar(seg.text, k=4, query_vec=qvec)
        sentences = await self.retriever.similar_sentences(
            user.id, seg.text, k=2, exclude=seg.id, query_vec=qvec
        )
        grounded = False
        citations: list[Citation] = []
        body = NOT_FOUND_BODY
        if grammar:
            all_cites = _citations(grammar, sentences)
            user_msg = (
                f"Sentence: {seg.text}\nTranslation: {seg.translation or '(none)'}\n\n"
                f"Sources:\n{_format_sources(grammar, sentences)}"
            )
            raw = (await self.llm.complete(SYSTEM, user_msg, max_tokens=500)).strip()
            used = cited_numbers(raw) & {c.n for c in all_cites}
            if NO_SOURCES in raw or not used:
                log.info("explanation_ungrounded", segment_id=str(seg.id))
            else:
                grounded = True
                body = raw
                citations = [c for c in all_cites if c.n in used]
        dumped = [c.model_dump(mode="json") for c in citations]
        # Upsert: two concurrent requests for one sentence must not collide on the cache key.
        stmt = insert(Explanation).values(
            user_id=user.id,
            sentence_hash=h,
            model=self.llm.name,
            body=body,
            grounded=grounded,
            citations=dumped,
        )
        await self.s.execute(
            stmt.on_conflict_do_update(
                index_elements=[Explanation.user_id, Explanation.sentence_hash, Explanation.model],
                set_={
                    "body": stmt.excluded.body,
                    "grounded": stmt.excluded.grounded,
                    "citations": stmt.excluded.citations,
                    "updated_at": func.now(),
                },
            )
        )
        await self.s.commit()
        return ExplanationOut(
            segment_id=seg.id,
            sentence=seg.text,
            model=self.llm.name,
            grounded=grounded,
            body=body,
            citations=citations,
            cached=False,
        )


class _NullEmbedder:
    """Used when the API has no query embedder: retrieval relies on stored vectors."""

    name = "none"
    dim = 0

    async def embed(self, texts: list[str]) -> list[list[float]]:
        raise ConflictError("No embedding model is available in the API process")
