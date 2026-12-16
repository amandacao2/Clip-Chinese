"""Enumerations stored as Postgres enums/strings."""

from enum import StrEnum


class ClipStatus(StrEnum):
    queued = "queued"
    processing = "processing"
    done = "done"
    failed = "failed"


class ClipStage(StrEnum):
    queued = "queued"
    extracting_audio = "extracting_audio"
    transcribing = "transcribing"
    ocr = "ocr"
    merging = "merging"
    analyzing = "analyzing"
    done = "done"
    failed = "failed"


class SegmentSource(StrEnum):
    asr = "asr"
    ocr = "ocr"
    merged = "merged"
    user = "user"


class VocabState(StrEnum):
    unknown = "unknown"
    learning = "learning"
    known = "known"
    ignored = "ignored"


class ScriptPref(StrEnum):
    simplified = "simplified"
    traditional = "traditional"
