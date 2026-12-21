"""Turn per-frame OCR lines into timed subtitle segments.

Frames are sampled at a fixed rate from the subtitle band. For each frame we keep the
lines that look like subtitles (mostly CJK, horizontally centred, sane height), join
multi-line captions top-to-bottom, then merge runs of consecutive frames showing the
same caption (fuzzy match, since OCR flickers) into one segment. Text that stays on
screen for most of the clip is treated as a watermark and dropped.
"""

from collections import Counter
from dataclasses import dataclass

from app.providers.ocr import OcrLine
from app.services.textnorm import cjk_ratio, normalize, similarity, strip_punct

# start_frame, end_frame, (text, score) readings
type _Run = tuple[int, int, list[tuple[str, float]]]


@dataclass
class OcrSegment:
    start_ms: int
    end_ms: int
    text: str
    confidence: float
    frames: int


def is_subtitle_line(line: OcrLine, min_score: float = 0.6) -> bool:
    x0, y0, x1, y1 = line.box
    text = strip_punct(line.text)
    if line.score < min_score or len(text) < 2 or cjk_ratio(text) < 0.6:
        return False
    centre = (x0 + x1) / 2
    height = y1 - y0
    return 0.2 <= centre <= 0.8 and 0.02 <= height <= 0.35


def frame_text(lines: list[OcrLine]) -> tuple[str, float]:
    subs = sorted((ln for ln in lines if is_subtitle_line(ln)), key=lambda ln: ln.box[1])
    if not subs:
        return "", 0.0
    text = normalize("".join(ln.text.strip() for ln in subs))
    return text, sum(ln.score for ln in subs) / len(subs)


def remove_static_lines(frames: list[list[OcrLine]], fraction: float) -> list[list[OcrLine]]:
    """Drop lines (usernames, channel logos) that appear in most frames of the clip."""
    if len(frames) < 4:
        return frames
    seen: Counter[str] = Counter()
    for lines in frames:
        seen.update({strip_punct(normalize(ln.text)) for ln in lines})
    static = {t for t, n in seen.items() if n >= fraction * len(frames)}
    if not static:
        return frames
    return [
        [ln for ln in lines if strip_punct(normalize(ln.text)) not in static] for lines in frames
    ]


def track(
    frames: list[list[OcrLine]],
    fps: float,
    duration_ms: int,
    same_threshold: float = 0.75,
    min_frames: int = 2,
    watermark_fraction: float = 0.6,
) -> list[OcrSegment]:
    step = 1000.0 / fps
    frames = remove_static_lines(frames, watermark_fraction)

    def matches(variants: list[tuple[str, float]], text: str) -> bool:
        # Compare with every reading in the run, not just the last: one misread frame
        # must not split a caption in two.
        return max(similarity(v, text) for v, _ in variants) >= same_threshold

    runs: list[_Run] = []
    for i, lines in enumerate(frames):
        text, score = frame_text(lines)
        if not text:
            continue
        if runs:
            start, end, variants = runs[-1]
            if i - end <= 2 and matches(variants, text):
                runs[-1] = (start, i, [*variants, (text, score)])
                continue
        runs.append((i, i, [(text, score)]))

    # Drop flicker (single low-confidence frames), then re-join neighbouring runs of the
    # same caption that a dropped misread had separated.
    kept: list[_Run] = []
    for run in runs:
        _, _, variants = run
        if len(variants) < min_frames and max(sc for _, sc in variants) < 0.95:
            continue
        if kept:
            p_start, p_end, p_variants = kept[-1]
            if run[0] - p_end <= 3 and matches(p_variants, _vote(variants)):
                kept[-1] = (p_start, run[1], p_variants + variants)
                continue
        kept.append(run)

    segments: list[OcrSegment] = []
    for start, end, variants in kept:
        n = len(variants)
        segments.append(
            OcrSegment(
                start_ms=int(start * step),
                end_ms=min(int((end + 1) * step), duration_ms or int((end + 1) * step)),
                text=_vote(variants),
                confidence=round(sum(sc for _, sc in variants) / n, 4),
                frames=n,
            )
        )

    if duration_ms > 0:
        on_screen: Counter[str] = Counter()
        for seg in segments:
            on_screen[strip_punct(seg.text)] += seg.end_ms - seg.start_ms
        marks = {t for t, ms in on_screen.items() if ms >= watermark_fraction * duration_ms}
        segments = [s for s in segments if strip_punct(s.text) not in marks]
    return segments


def _vote(variants: list[tuple[str, float]]) -> str:
    """Majority vote over a run's readings; ties go to the higher average score."""
    counts = Counter(t for t, _ in variants)
    return max(
        counts,
        key=lambda t: (counts[t], sum(sc for v, sc in variants if v == t) / counts[t]),
    )
