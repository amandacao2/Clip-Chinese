import type { DueCard, NewWord, Segment, Token } from "@/api/types";

export function token(over: Partial<Token> = {}): Token {
  return {
    idx: 0,
    word: "火锅",
    pinyin: "huǒ guō",
    is_word: true,
    char_start: 0,
    definition: "hot pot",
    vocab_state: "unknown",
    ...over,
  };
}

export function segment(over: Partial<Segment> = {}): Segment {
  return {
    id: "seg-1",
    idx: 0,
    start_ms: 0,
    end_ms: 2000,
    text: "吃火锅。",
    source: "merged",
    confidence: 0.92,
    asr_text: "吃火锅",
    ocr_text: "吃火锅。",
    translation: "Eat hot pot.",
    analyzed: true,
    tokens: [
      token({
        idx: 0,
        word: "吃",
        pinyin: "chī",
        vocab_state: "known",
      }),
      token({ idx: 1, char_start: 1 }),
      token({ idx: 2, word: "。", pinyin: "", is_word: false }),
    ],
    ...over,
  };
}

export function newWord(over: Partial<NewWord> = {}): NewWord {
  return {
    word: "火锅",
    pinyin: "huǒ guō",
    definition: "hotpot",
    state: "unknown",
    starred: false,
    ...over,
  };
}

export function dueCard(over: Partial<DueCard> = {}): DueCard {
  return {
    id: "card-1",
    word: "火锅",
    pinyin: "huǒ guō",
    definition: "hot pot",
    sentence: "我们去吃火锅吧。",
    highlight_start: 4,
    highlight_end: 6,
    translation: "Let's go eat hot pot.",
    clip_id: "clip-1",
    segment_id: "seg-1",
    start_ms: 0,
    end_ms: 2000,
    audio_url: null,
    due: new Date().toISOString(),
    state: 0,
    created_at: new Date().toISOString(),
    intervals: { again: "1m", hard: "6m", good: "10m", easy: "4d" },
    ...over,
  };
}
