"""Merge ASR and OCR transcripts into one timed transcript.

For each ASR segment we gather the OCR captions overlapping it in time:

* no OCR text: keep ASR (source=asr)
* texts agree closely (similarity ≥ AGREE): take the OCR wording, which is usually
  exact, keeping ASR's punctuation when the caption has none; if the caption was read
  with less confidence than the speech, resolve differing characters by confidence
  instead (source=merged)
* partial agreement (≥ COMBINE): align character by character and resolve each
  disagreement in favour of the more confident source (source=merged)
* disagreement: keep whichever source is more confident (source=asr|ocr)

High-confidence OCR captions with no overlapping speech (e.g. on-screen text over
music) are kept as OCR-only segments. Everything is normalised to Simplified.
"""

from difflib import SequenceMatcher

from app.models import SegmentSource
from app.providers.asr import AsrSegment
from app.services.ocr_track import OcrSegment
from app.services.textnorm import SENTENCE_END, normalize, similarity, strip_punct
from app.services.transcript import SegmentDraft

AGREE = 0.85
COMBINE = 0.5
OCR_ONLY_MIN_CONF = 0.85
OCR_WEIGHT = 0.95  # OCR scores run slightly optimistic relative to ASR confidence


def overlap_ms(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def _overlaps(asr: AsrSegment, ocr: OcrSegment) -> bool:
    ov = overlap_ms(asr.start_ms, asr.end_ms, ocr.start_ms, ocr.end_ms)
    shorter = max(1, min(asr.end_ms - asr.start_ms, ocr.end_ms - ocr.start_ms))
    return ov / shorter >= 0.3


def combine(asr_text: str, ocr_text: str, asr_conf: float, ocr_conf: float) -> str:
    """Character-level combination of two readings of the same utterance."""
    a, o = strip_punct(asr_text), strip_punct(ocr_text)
    out: list[str] = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, o, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(a[i1:i2])
        elif op == "replace":
            out.append(o[j1:j2] if ocr_conf * OCR_WEIGHT >= asr_conf else a[i1:i2])
        elif op == "delete":  # only in ASR
            if asr_conf > ocr_conf * OCR_WEIGHT:
                out.append(a[i1:i2])
        elif op == "insert" and ocr_conf * OCR_WEIGHT >= asr_conf:  # only in OCR
            out.append(o[j1:j2])
    return "".join(out)


def _with_punct(text: str, punct_source: str) -> str:
    if text and text[-1] not in SENTENCE_END + "，" and punct_source:
        last = punct_source.rstrip()[-1:]
        if last in SENTENCE_END:
            return text + last
    return text


def merge(asr: list[AsrSegment], ocr: list[OcrSegment]) -> list[SegmentDraft]:
    used: set[int] = set()
    drafts: list[SegmentDraft] = []
    for seg in asr:
        asr_text = normalize(seg.text)
        if not asr_text:
            continue
        hits = [i for i, o in enumerate(ocr) if _overlaps(seg, o)]
        used.update(hits)
        if not hits:
            drafts.append(
                SegmentDraft(
                    seg.start_ms,
                    seg.end_ms,
                    asr_text,
                    SegmentSource.asr,
                    seg.confidence,
                    asr_text,
                    seg.confidence,
                )
            )
            continue
        ocr_text = "".join(ocr[i].text for i in hits)
        ocr_conf = sum(ocr[i].confidence for i in hits) / len(hits)
        sim = similarity(asr_text, ocr_text)
        if sim >= AGREE:
            # Near-identical: captions are usually exact, but a shaky OCR read must not
            # overrule a confident ASR character, so fall back to per-character voting.
            if ocr_conf * OCR_WEIGHT >= seg.confidence:
                text = _with_punct(ocr_text, asr_text)
            else:
                text = _with_punct(combine(asr_text, ocr_text, seg.confidence, ocr_conf), asr_text)
            source = SegmentSource.merged
            conf = max(seg.confidence, ocr_conf * OCR_WEIGHT)
        elif sim >= COMBINE:
            text = _with_punct(combine(asr_text, ocr_text, seg.confidence, ocr_conf), asr_text)
            source = SegmentSource.merged
            conf = (seg.confidence + ocr_conf * OCR_WEIGHT) / 2
        elif ocr_conf * OCR_WEIGHT > seg.confidence:
            text, source, conf = _with_punct(ocr_text, asr_text), SegmentSource.ocr, ocr_conf
        else:
            text, source, conf = asr_text, SegmentSource.asr, seg.confidence
        drafts.append(
            SegmentDraft(
                seg.start_ms,
                seg.end_ms,
                text,
                source,
                conf,
                asr_text,
                seg.confidence,
                ocr_text,
                round(ocr_conf, 4),
            )
        )

    for i, o in enumerate(ocr):
        if i in used or o.confidence < OCR_ONLY_MIN_CONF:
            continue
        drafts.append(
            SegmentDraft(
                o.start_ms,
                o.end_ms,
                o.text,
                SegmentSource.ocr,
                o.confidence,
                None,
                None,
                o.text,
                o.confidence,
            )
        )
    drafts.sort(key=lambda d: (d.start_ms, d.end_ms))
    return drafts
