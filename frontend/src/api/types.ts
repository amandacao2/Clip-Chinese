export type ClipStatus = "queued" | "processing" | "done" | "failed";
export type ClipStage =
  | "queued"
  | "extracting_audio"
  | "transcribing"
  | "ocr"
  | "merging"
  | "analyzing"
  | "done"
  | "failed";
export type VocabState = "unknown" | "learning" | "known" | "ignored";
export type Script = "simplified" | "traditional";
export type Rating = "again" | "hard" | "good" | "easy";

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface User {
  id: string;
  email: string;
  script_pref: Script;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token: string;
}

export interface Clip {
  id: string;
  title: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  status: ClipStatus;
  stage: ClipStage;
  progress: number;
  error: string | null;
  attempts: number;
  duration_ms: number | null;
  has_video: boolean;
  stats: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface ClipDetail extends Clip {
  media_url: string | null;
  audio_url: string | null;
}

export interface ClipAccepted {
  clip: Clip;
  job: { id: string; status: string };
}

export interface Token {
  idx: number;
  word: string;
  display: string;
  pinyin: string;
  hsk_level: number | null;
  is_word: boolean;
  char_start: number;
  definition: string;
  vocab_state: VocabState;
}

export interface Segment {
  id: string;
  idx: number;
  start_ms: number;
  end_ms: number;
  text: string;
  display_text: string;
  source: "asr" | "ocr" | "merged" | "user";
  confidence: number;
  asr_text: string | null;
  ocr_text: string | null;
  translation: string | null;
  analyzed: boolean;
  tokens: Token[];
}

export interface Transcript {
  clip_id: string;
  script: Script;
  segments: Segment[];
}

export interface WordStat {
  word: string;
  pinyin: string;
  definition: string;
  hsk_level: number | null;
  count: number;
  score: number;
}

export interface ClipAnalysis {
  clip_id: string;
  total_words: number;
  unique_words: number;
  known_pct: number;
  hsk_distribution: Record<string, number>;
  top_unknown: WordStat[];
}

export interface Citation {
  n: number;
  kind: "grammar" | "sentence";
  title: string;
  snippet: string;
  slug: string | null;
  segment_id: string | null;
  clip_id: string | null;
  start_ms: number | null;
}

export interface Explanation {
  segment_id: string;
  sentence: string;
  model: string;
  grounded: boolean;
  body: string;
  citations: Citation[];
  cached: boolean;
}

export interface Card {
  id: string;
  word: string;
  pinyin: string;
  definition: string;
  sentence: string;
  highlight_start: number;
  highlight_end: number;
  translation: string | null;
  clip_id: string | null;
  segment_id: string | null;
  start_ms: number;
  end_ms: number;
  audio_url: string | null;
  due: string;
  state: number;
  created_at: string;
}

export interface DueCard extends Card {
  intervals: Record<Rating, string>;
}

export interface DueResponse {
  due_count: number;
  total: number;
  cards: DueCard[];
}

export interface VocabEntry {
  word: string;
  state: VocabState;
  hsk_level: number | null;
  updated_at: string;
}

export interface SearchHit {
  segment_id: string;
  clip_id: string;
  clip_title: string;
  text: string;
  translation: string | null;
  start_ms: number;
  score: number | null;
}

export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string;
  request_id?: string;
  errors?: { loc: (string | number)[]; msg: string }[];
  [key: string]: unknown;
}
