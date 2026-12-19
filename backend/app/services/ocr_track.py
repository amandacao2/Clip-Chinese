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
    runs: list[tuple[int, int, list[tuple[str, float]]]] = []  # start_frame, end_frame, variants
    for i, lines in enumerate(frames):
        text, score = frame_text(lines)
        if not text:
            continue
        if runs:
            start, end, variants = runs[-1]
            prev_text = variants[-1][0]
            if i - end <= 2 and similarity(prev_text, text) >= same_threshold:
                variants.append((text, score))
                runs[-1] = (start, i, variants)
                continue
        runs.append((i, i, [(text, score)]))

    segments: list[OcrSegment] = []
    for start, end, variants in runs:
        n = len(variants)
        best_conf = max(s for _, s in variants)
        if n < min_frames and best_conf < 0.95:
            continue
        # Majority vote over variants; tie-break by average score.
        counts = Counter(t for t, _ in variants)
        text = max(
            counts,
            key=lambda t: (counts[t], sum(s for v, s in variants if v == t) / counts[t]),
        )
        seg = OcrSegment(
            start_ms=int(start * step),
            end_ms=min(int((end + 1) * step), duration_ms or int((end + 1) * step)),
            text=text,
            confidence=round(sum(s for _, s in variants) / n, 4),
            frames=n,
        )
        segments.append(seg)

    if duration_ms > 0:
        on_screen: Counter[str] = Counter()
        for seg in segments:
            on_screen[strip_punct(seg.text)] += seg.end_ms - seg.start_ms
        marks = {t for t, ms in on_screen.items() if ms >= watermark_fraction * duration_ms}
        segments = [s for s in segments if strip_punct(s.text) not in marks]
    return segments
