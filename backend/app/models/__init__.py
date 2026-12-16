"""ORM models; importing this module registers every table on Base.metadata."""

from app.models.clip import EMBEDDING_DIM, Clip, Job, Segment, Token
from app.models.enums import ClipStage, ClipStatus, ScriptPref, SegmentSource, VocabState
from app.models.reference import DictionaryEntry, GrammarChunk, GrammarPoint, HskWord
from app.models.study import Card, Explanation, ReviewLog, Vocab
from app.models.user import RefreshToken, User

__all__ = [
    "EMBEDDING_DIM",
    "Card",
    "Clip",
    "ClipStage",
    "ClipStatus",
    "DictionaryEntry",
    "Explanation",
    "GrammarChunk",
    "GrammarPoint",
    "HskWord",
    "Job",
    "RefreshToken",
    "ReviewLog",
    "ScriptPref",
    "Segment",
    "SegmentSource",
    "Token",
    "User",
    "Vocab",
    "VocabState",
]
