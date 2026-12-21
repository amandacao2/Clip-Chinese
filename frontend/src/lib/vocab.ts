import type { Token, VocabState } from "@/api/types";

export const VOCAB_LABEL: Record<VocabState, string> = {
  unknown: "New",
  learning: "Learning",
  known: "Known",
  ignored: "Ignored",
};

const STATE_CLASS: Record<VocabState, string> = {
  unknown: "bg-amber-100 text-amber-950 hover:bg-amber-200",
  learning: "bg-sky-100 text-sky-950 hover:bg-sky-200",
  known: "hover:bg-slate-200",
  ignored: "text-slate-400 hover:bg-slate-100",
};

export function tokenClass(token: Token): string {
  return token.is_word ? STATE_CLASS[token.vocab_state] : "";
}

/** Index of the segment playing at `ms`, or -1. Segments are sorted by start. */
export function activeSegmentIndex(segments: { start_ms: number; end_ms: number }[], ms: number) {
  let lo = 0;
  let hi = segments.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const seg = segments[mid];
    if (seg === undefined) break;
    if (seg.start_ms <= ms) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  const seg = found >= 0 ? segments[found] : undefined;
  return seg && ms < seg.end_ms ? found : -1;
}
