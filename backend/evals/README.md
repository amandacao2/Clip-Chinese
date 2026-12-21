# Evaluation harness

```bash
# Postgres with reference data seeded (`python -m app.seed reference`), plus
# espeak-ng, ffmpeg, tesseract-ocr + tesseract-ocr-chi-sim and a CJK font.
uv sync --extra asr
uv run python -m evals.run --check                 # faster-whisper + Tesseract + retrieval
uv run python -m evals.run --ocr paddle --check    # with the `ml` extra installed
uv run python -m evals.run --asr none --ocr none   # retrieval only
```

* **Transcription.** `data/clips.json` lists nine short dialogues. `synth.py` speaks each
  line with espeak-ng and renders a 540×960 video with the line burned in as a subtitle
  while it is spoken, over a busy Mandelbrot background, with a static `@clipzh`
  watermark in the subtitle band. One clip is audio-only. The harness then runs the
  production code paths (audio and frame extraction, the ASR and OCR providers, caption
  tracking, ASR/OCR merging) and reports corpus-level character error rate (CER) after
  normalising script, punctuation and spacing.
* **Retrieval.** `data/grammar_queries.json` holds 26 new sentences labelled with the
  grammar point that should be retrieved, plus 4 that should retrieve nothing. Reported:
  hit@1, hit@3 and MRR over the positives, and the share of negatives where retrieval
  correctly abstains.

Results are written to `results/latest.json` (per-clip CER, misses) and
`results/latest.md`. `--check` fails when a metric misses `thresholds.json`; CI runs it
with faster-whisper `small`, Tesseract and the hashing embedder.

espeak-ng's Mandarin voice is robotic, so ASR CER here is a pessimistic bound for real
speech; the merged CER shows how much the subtitle track recovers.
