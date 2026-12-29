"""Word segmentation and per-segment analysis."""

import asyncio
import importlib.resources
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import Segment, Token
from app.providers.embeddings import EmbeddingProvider
from app.providers.llm import LlmProvider
from app.services.dictionary import Dictionary
from app.services.pinyin_util import sentence_pinyin
from app.services.textnorm import CJK_RE
from app.services.translate import translate_lines

log = get_logger(__name__)


@dataclass(frozen=True)
class Tok:
    word: str
    start: int
    is_word: bool


def _is_word(w: str) -> bool:
    return bool(CJK_RE.search(w)) or any(c.isalnum() for c in w)


def _dict_words(path: str) -> set[str]:
    with open(path, encoding="utf-8") as fh:
        return {line.split()[0] for line in fh if line.strip() and not line.startswith("#")}


class Segmenter:
    """jieba tokenizer tuned for learners.

    * the bundled slang dictionary and an optional user dictionary are added so those
      words are kept whole;
    * jieba compounds that are not dictionary entries (吃火锅, 别跟我) are split into
      the longest dictionary words they contain, so every token can be looked up.
    """

    def __init__(
        self,
        user_dict: str | None = None,
        lexicon: set[str] | None = None,
    ) -> None:
        import logging

        import jieba

        jieba.setLogLevel(logging.WARNING)
        self._tok: Any = jieba.Tokenizer()
        self._tok.initialize()
        bundled = str(importlib.resources.files("app.resources") / "user_dict.txt")
        self._tok.load_userdict(bundled)
        custom = _dict_words(bundled)
        if user_dict and Path(user_dict).exists():
            self._tok.load_userdict(user_dict)
            custom |= _dict_words(user_dict)
        self.lexicon: set[str] = set()
        if lexicon:
            self.lexicon = lexicon | custom
        self._max_len = max((len(w) for w in self.lexicon), default=1)
        self._max_freq = max(self._tok.FREQ.values()) if self._tok.FREQ else 1

    def tokenize(self, text: str) -> list[Tok]:
        out: list[Tok] = []
        for w, start, _ in self._tok.tokenize(text):
            if not w.strip():
                continue
            if self.lexicon and len(w) > 1 and w not in self.lexicon and CJK_RE.search(w):
                out.extend(self._split(w, start))
            else:
                out.append(Tok(w, start, _is_word(w)))
        return out

    def _split(self, word: str, start: int) -> list[Tok]:
        """Forward maximum matching against the lexicon (single characters as fallback)."""
        toks: list[Tok] = []
        i = 0
        while i < len(word):
            for n in range(min(self._max_len, len(word) - i), 0, -1):
                piece = word[i : i + n]
                if n == 1 or piece in self.lexicon:
                    toks.append(Tok(piece, start + i, _is_word(piece)))
                    i += n
                    break
        return toks

    def frequency_weight(self, word: str) -> float:
        """Corpus frequency in [0, 1] (log-scaled jieba dictionary frequency)."""
        f = self._tok.FREQ.get(word, 0)
        return math.log1p(f) / math.log1p(self._max_freq)


_segmenter: Segmenter | None = None
_segmenter_lock = asyncio.Lock()


def _build_segmenter(settings: Settings) -> Segmenter:
    lexicon = Dictionary(settings.cedict_path).headwords()
    return Segmenter(settings.jieba_user_dict, lexicon)


async def get_segmenter(settings: Settings) -> Segmenter:
    """Process-wide segmenter (built once: loading jieba and the word list takes ~1 s)."""
    global _segmenter
    async with _segmenter_lock:
        if _segmenter is None:
            _segmenter = await asyncio.to_thread(_build_segmenter, settings)
        return _segmenter


async def analyze_segments(
    session: AsyncSession,
    segments: list[Segment],
    segmenter: Segmenter,
    dictionary: Dictionary,
    llm: LlmProvider | None,
    embedder: EmbeddingProvider | None = None,
) -> None:
    """Tokenise, add pinyin and word translations, translate and embed (batched).
    Replaces existing tokens."""
    if not segments:
        return
    ids = [s.id for s in segments]
    await session.execute(delete(Token).where(Token.segment_id.in_(ids)))
    tokenized = {s.id: segmenter.tokenize(s.text) for s in segments}
    pinyin = {sid: sentence_pinyin([t.word for t in toks]) for sid, toks in tokenized.items()}
    words = {
        (t.word, pin)
        for sid, toks in tokenized.items()
        for t, pin in zip(toks, pinyin[sid], strict=True)
        if t.is_word
    }
    definitions = await asyncio.to_thread(dictionary.translate, words)
    translations: list[str | None] = [None] * len(segments)
    if llm is not None:
        translations = await translate_lines(llm, [s.text for s in segments])
    vectors: list[list[float] | None] = [None] * len(segments)
    if embedder is not None:
        vectors = list(await embedder.embed([s.text for s in segments]))
    now = datetime.now(UTC)
    for seg, translation, vec in zip(segments, translations, vectors, strict=True):
        toks = tokenized[seg.id]
        session.add_all(
            Token(
                id=uuid.uuid4(),
                segment_id=seg.id,
                idx=i,
                word=t.word,
                pinyin=pin if t.is_word else "",
                definition=definitions[t.word, pin] if t.is_word else "",
                is_word=t.is_word,
                char_start=t.start,
            )
            for i, (t, pin) in enumerate(zip(toks, pinyin[seg.id], strict=True))
        )
        seg.tokens_text = " ".join(t.word for t in toks if t.is_word)
        if translation is not None:
            seg.translation = translation
        if vec is not None:
            seg.embedding = vec
        seg.analyzed_at = now
    await session.flush()
