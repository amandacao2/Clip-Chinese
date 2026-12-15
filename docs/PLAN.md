# Build plan

## Architecture

```mermaid
flowchart LR
  UI[React + Vite SPA] -->|/api/v1| API[FastAPI api]
  API --> PG[(Postgres 16 + pgvector)]
  API --> R[(Redis: arq queue, rate limits)]
  API --> S3[(MinIO / S3)]
  R --> W[arq workers]
  W -->|ffmpeg| S3
  W --> ASR[faster-whisper]
  W --> OCR[PaddleOCR]
  W --> NLP[jieba · pypinyin · OpenCC · CC-CEDICT · HSK 3.0]
  W --> LLM[LLM provider: OpenAI-compatible or Ollama]
  W --> EMB[Embedding provider: bge-m3]
  W --> PG
```

## Data model

| Table | Key columns | Indexes |
|---|---|---|
| users | email, password_hash (argon2), settings (script pref) | unique(email) |
| refresh_tokens | user_id, token_hash, expires_at, revoked_at | unique(token_hash) |
| clips | user_id, title, status, stage, progress, error, media_key, audio_key, duration_s, sha256 | (user_id, created_at, id) |
| jobs | clip_id, kind, attempts, idempotency_key, started_at, finished_at | unique(idempotency_key) |
| segments | clip_id, idx, start_ms, end_ms, text, source, confidence, asr_text, ocr_text, text_hash, translation, embedding vector(1024), tsv | (clip_id, idx), HNSW(embedding), GIN(tsv), GIN trgm(text) |
| tokens | segment_id, idx, word, pinyin, hsk_level, is_punct | (segment_id, idx), (word) |
| dictionary_entries | simplified, traditional, pinyin, definitions | (simplified), (traditional) |
| hsk_words | word, level | unique(word) |
| grammar_points / grammar_chunks | slug, title, level / point_id, content, embedding, tsv | HNSW(embedding), GIN(tsv), GIN trgm(content) |
| explanations | sentence_hash, model, user_id, body, citations | unique(sentence_hash, model) |
| cards | user_id, word, pinyin, definition, segment_id, clip_id, audio_key, fsrs_card JSON, due | (user_id, due), unique(user_id, word, segment_id) |
| review_logs | card_id, user_id, rating, reviewed_at, fsrs_log JSON | (card_id) |
| vocab | user_id, word, state | unique(user_id, word), (user_id, state) |

## Repo layout

```
backend/app/{api,services,repositories,workers,providers,models,schemas,core}
backend/tests  backend/alembic
frontend/
data/grammar_kb/      seeded grammar knowledge base (markdown)
evals/                synthetic clip generator, CER and hit@k harness
deploy/{docker,helm,kind}
.github/workflows
```

## Phases

1. Scaffold, tooling, pre-commit, CI lint and types
2. Config, JSON logging, request IDs, problem+json, DB models, Alembic, health/readiness
3. Auth (argon2, JWT access + refresh, rate limits)
4. MinIO storage, content-sniffed upload validation, clips API, arq job pipeline with status and retry
5. ffmpeg audio extraction and faster-whisper ASR
6. PaddleOCR subtitle OCR, ASR/OCR merge, OpenCC
7. NLP analysis: jieba, pypinyin, CC-CEDICT, HSK 3.0, translation, clip stats, segment edits
8. Grammar knowledge base (60+ points), embeddings, hybrid retrieval
9. Grounded grammar explanations with citations, caching, search
10. Cards, audio snippets, FSRS reviews, Anki and CSV export, vocab states
11. Frontend: auth, library, upload with live status
12. Frontend: transcript, popovers, player sync, review and vocab screens, Vitest + Playwright
13. Eval harness (synthetic TTS + rendered-subtitle clips), CER and hit@k gates
14. Docker images (CPU and GPU), compose, seed, `make up`
15. Helm chart, KEDA, kind smoke tests in CI, tag releases
16. README and end-to-end verification
