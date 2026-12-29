import type { NewWord } from "@/api/types";

export interface DeckState {
  /** The card on top comes first. */
  cards: NewWord[];
  known: number;
  /** What the last answer changed, to undo it. */
  last: { cards: NewWord[]; known: number; card: NewWord } | null;
}

export type DeckAction =
  | { type: "known" }
  | { type: "unknown"; position: number }
  | { type: "star"; starred: boolean }
  | { type: "undo" }
  | { type: "restore"; card: NewWord };

/** Fisher–Yates, on a copy. */
export function shuffle<T>(items: T[], random = Math.random): T[] {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    const a = out[i] as T;
    out[i] = out[j] as T;
    out[j] = a;
  }
  return out;
}

/** A random place for a missed card among the `rest`, at least a few cards away. */
export function reinsertAt(rest: number, random = Math.random): number {
  const min = Math.min(3, rest);
  return min + Math.floor(random() * (rest - min + 1));
}

export function startDeck(words: NewWord[]): DeckState {
  return { cards: shuffle(words), known: 0, last: null };
}

export function deckReducer(state: DeckState, action: DeckAction): DeckState {
  const [top, ...rest] = state.cards;
  switch (action.type) {
    case "known":
      if (!top) return state;
      return {
        cards: rest,
        known: state.known + 1,
        last: { cards: state.cards, known: state.known, card: top },
      };
    case "unknown":
      if (!top) return state;
      return {
        cards: rest.toSpliced(action.position, 0, { ...top, starred: true }),
        known: state.known,
        last: { cards: state.cards, known: state.known, card: top },
      };
    case "star":
      if (!top) return state;
      // Undo would bring the old star back, so it starts over.
      return { ...state, cards: [{ ...top, starred: action.starred }, ...rest], last: null };
    case "undo":
      if (!state.last) return state;
      return { cards: state.last.cards, known: state.last.known, last: null };
    case "restore":
      // Saving "known" failed: the word goes back in the deck.
      if (state.cards.some((c) => c.word === action.card.word)) return state;
      return {
        cards: [...state.cards, action.card],
        known: Math.max(0, state.known - 1),
        last: null,
      };
  }
}
