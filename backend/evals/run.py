"""Evaluation harness.

    python -m evals.run [--asr faster_whisper|none] [--ocr tesseract|paddle|none]
                        [--no-retrieval] [--check]

1. Renders synthetic clips (espeak-ng speech + burned-in subtitles, see `evals.synth`).
2. Runs the real pipeline pieces on them (audio/frame extraction, ASR, OCR + tracking,
   ASR/OCR merge) and reports corpus-level character error rate for each.
3. Runs grammar retrieval on labelled sentences against the seeded knowledge base and
   reports hit@1, hit@3, MRR and how often it correctly abstains.

Results go to `evals/results/latest.{json,md}`. With `--check`, exits non-zero when a
metric misses its threshold in `evals/thresholds.json`.
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.providers.asr import AsrProvider
from app.providers.ocr import OcrProvider
from app.services.media import extract_audio, extract_frames, probe
from app.services.merge import merge
from app.services.ocr_track import track

from evals.metrics import cer_counts, hit_at_k, reciprocal_rank
from evals.synth import Clip, render_all

HERE = Path(__file__).parent
DATA = HERE / "data"


@dataclass
class CerTotals:
    edits: int = 0
    chars: int = 0
    per_clip: dict[str, float] = field(default_factory=dict)

    def add(self, clip_id: str, reference: str, hypothesis: str) -> None:
        e, n = cer_counts(reference, hypothesis)
        self.edits += e
        self.chars += n
        self.per_clip[clip_id] = round(e / n, 4) if n else 0.0

    @property
    def cer(self) -> float:
        return round(self.edits / self.chars, 4) if self.chars else 0.0


async def eval_transcription(
    clips: list[Clip],
    asr: AsrProvider | None,
    ocr: OcrProvider | None,
    settings: Settings,
    work: Path,
) -> dict[str, Any]:
    totals = {"asr": CerTotals(), "ocr": CerTotals(), "merged": CerTotals()}
    samples: list[dict[str, str]] = []
    for clip in clips:
        d = work / clip.id
        d.mkdir(parents=True, exist_ok=True)
        info = await probe(clip.path)
        asr_segs = []
        if asr is not None:
            wav = d / "audio.wav"
            await extract_audio(clip.path, wav, d / "audio.m4a")
            asr_segs = await asyncio.to_thread(asr.transcribe, wav)
            totals["asr"].add(clip.id, clip.reference, "".join(s.text for s in asr_segs))
        ocr_segs = []
        if ocr is not None:
            frames = await extract_frames(
                clip.path, d / "frames", settings.ocr_fps, settings.ocr_band
            )
            lines = await asyncio.to_thread(ocr.read, frames)
            ocr_segs = track(lines, settings.ocr_fps, int(info.duration_s * 1000))
            if clip.subtitles:
                totals["ocr"].add(clip.id, clip.reference, "".join(s.text for s in ocr_segs))
        merged = "".join(s.text for s in merge(asr_segs, ocr_segs))
        if asr is not None:
            totals["merged"].add(clip.id, clip.reference, merged)
        sample = {"clip": clip.id, "reference": clip.reference, "merged": merged}
        if asr is not None:
            sample["asr"] = "".join(s.text for s in asr_segs)
        samples.append(sample)
    out: dict[str, Any] = {"samples": samples}
    if asr is not None:
        out["asr_cer"] = totals["asr"].cer
        out["merged_cer"] = totals["merged"].cer
        out["asr_per_clip"] = totals["asr"].per_clip
        out["merged_per_clip"] = totals["merged"].per_clip
    if ocr is not None:
        out["ocr_cer"] = totals["ocr"].cer
        out["ocr_per_clip"] = totals["ocr"].per_clip
    return out


async def eval_retrieval(settings: Settings) -> dict[str, Any]:
    from app.db.session import make_engine, make_sessionmaker
    from app.services.grammar_kb import seed_grammar
    from app.services.nlp import get_segmenter
    from app.services.retrieval import Retriever
    from app.workers.providers import build_embedder

    queries = json.loads((DATA / "grammar_queries.json").read_text(encoding="utf-8"))["queries"]
    embedder = build_embedder(settings)
    engine = make_engine(settings)
    sm = make_sessionmaker(engine)
    rows: list[dict[str, Any]] = []
    try:
        async with sm() as s:
            segmenter = await get_segmenter(s, settings.jieba_user_dict)
            await seed_grammar(s, embedder, segmenter)
            retriever = Retriever(
                s, embedder, segmenter, settings.retrieval_min_score, settings.retrieval_min_dense
            )
            for q in queries:
                hits = await retriever.grammar(q["sentence"], k=5)
                rows.append(
                    {
                        "sentence": q["sentence"],
                        "expected": q["expected"],
                        "retrieved": [h.slug for h in hits],
                    }
                )
    finally:
        await engine.dispose()
    pos = [r for r in rows if r["expected"]]
    neg = [r for r in rows if not r["expected"]]
    return {
        "embedder": embedder.name,
        "queries": len(rows),
        "hit_at_1": round(
            sum(hit_at_k(r["expected"], r["retrieved"], 1) for r in pos) / len(pos), 4
        ),
        "hit_at_3": round(
            sum(hit_at_k(r["expected"], r["retrieved"], 3) for r in pos) / len(pos), 4
        ),
        "mrr": round(
            sum(reciprocal_rank(r["expected"], r["retrieved"]) for r in pos) / len(pos), 4
        ),
        "abstain_accuracy": round(sum(not r["retrieved"] for r in neg) / len(neg), 4)
        if neg
        else 1.0,
        "misses": [r for r in pos if not hit_at_k(r["expected"], r["retrieved"], 3)]
        + [r for r in neg if r["retrieved"]],
    }


THRESHOLD_KEYS = {
    "asr_cer": ("transcription", "max"),
    "ocr_cer": ("transcription", "max"),
    "merged_cer": ("transcription", "max"),
    "hit_at_1": ("retrieval", "min"),
    "hit_at_3": ("retrieval", "min"),
    "mrr": ("retrieval", "min"),
    "abstain_accuracy": ("retrieval", "min"),
}


def check(report: dict[str, Any], thresholds: dict[str, float]) -> list[str]:
    failures = []
    for key, limit in thresholds.items():
        section, kind = THRESHOLD_KEYS[key]
        value = report.get(section, {}).get(key)
        if value is None:
            continue
        if (kind == "max" and value > limit) or (kind == "min" and value < limit):
            failures.append(f"{key}={value} (threshold {kind} {limit})")
    return failures


def _cell(text: str, limit: int = 60) -> str:
    text = text.replace("|", "/").replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def to_markdown(report: dict[str, Any]) -> str:
    lines = ["| Metric | Value |", "| --- | --- |"]
    t, r = report.get("transcription", {}), report.get("retrieval", {})
    for key, label in (
        ("asr_cer", f"ASR CER ({report['config']['asr']})"),
        ("ocr_cer", f"OCR CER ({report['config']['ocr']})"),
        ("merged_cer", "Merged CER"),
    ):
        if key in t:
            lines.append(f"| {label} | {t[key]:.1%} |")
    for key, label in (
        ("hit_at_1", "Grammar retrieval hit@1"),
        ("hit_at_3", "Grammar retrieval hit@3"),
        ("mrr", "Grammar retrieval MRR"),
        ("abstain_accuracy", "Correct abstentions"),
    ):
        if key in r:
            lines.append(f"| {label} | {r[key]:.2f} |")
    if r:
        lines.append(f"\n{r['queries']} retrieval queries, embedder `{r['embedder']}`.")
    per_clip = t.get("asr_per_clip", {})
    if per_clip:
        lines += ["", "| Clip | ASR CER | Reference | ASR output |", "| --- | --- | --- | --- |"]
        for sample in t.get("samples", []):
            cid = sample["clip"]
            lines.append(
                f"| {cid} | {per_clip.get(cid, 0.0):.0%} | {_cell(sample['reference'])} "
                f"| {_cell(sample.get('asr', ''))} |"
            )
    return "\n".join(lines) + "\n"


async def main_async(args: argparse.Namespace) -> int:
    overrides: dict[str, Any] = {}
    if args.ocr != "none":
        overrides["ocr_provider"] = args.ocr
    if args.whisper_model:
        overrides["whisper_model"] = args.whisper_model
    settings = Settings(**overrides)
    report: dict[str, Any] = {
        "config": {"asr": args.asr, "ocr": args.ocr, "whisper_model": settings.whisper_model}
    }
    started = time.monotonic()
    if args.asr != "none" or args.ocr != "none":
        from app.workers.providers import build_asr, build_ocr

        asr = build_asr(settings) if args.asr != "none" else None
        ocr = build_ocr(settings) if args.ocr != "none" else None
        clips = render_all(DATA / "clips.json", args.work / "clips")
        report["transcription"] = await eval_transcription(clips, asr, ocr, settings, args.work)
    if not args.no_retrieval:
        report["retrieval"] = await eval_retrieval(settings)
    report["seconds"] = round(time.monotonic() - started, 1)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "latest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = to_markdown(report)
    (args.out / "latest.md").write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    if args.check:
        thresholds = json.loads(args.thresholds.read_text(encoding="utf-8"))
        failures = check(report, thresholds)
        for f in failures:
            sys.stderr.write(f"FAIL {f}\n")
        return 1 if failures else 0
    return 0


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m evals.run")
    p.add_argument("--asr", choices=["faster_whisper", "none"], default="faster_whisper")
    p.add_argument("--ocr", choices=["tesseract", "paddle", "none"], default="tesseract")
    p.add_argument("--whisper-model", default=None)
    p.add_argument("--no-retrieval", action="store_true")
    p.add_argument("--check", action="store_true", help="Fail when below thresholds")
    p.add_argument("--thresholds", type=Path, default=HERE / "thresholds.json")
    p.add_argument("--out", type=Path, default=HERE / "results")
    p.add_argument("--work", type=Path, default=Path("/tmp/clipzh-evals"))  # noqa: S108
    sys.exit(asyncio.run(main_async(p.parse_args())))


if __name__ == "__main__":
    main()
