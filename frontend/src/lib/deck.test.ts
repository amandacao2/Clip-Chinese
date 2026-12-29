import { newWord } from "@/test/fixtures";
import { deckReducer, reinsertAt, shuffle, startDeck, type DeckState } from "./deck";

const words = (s: DeckState) => s.cards.map((c) => c.word);
const start: DeckState = {
  cards: ["一", "二", "三"].map((word) => newWord({ word })),
  known: 0,
  last: null,
};

describe("deck", () => {
  it("shuffles without losing or repeating cards", () => {
    const items = [1, 2, 3, 4, 5];
    expect(shuffle(items, () => 0)).toEqual([2, 3, 4, 5, 1]);
    expect(shuffle(items).sort()).toEqual(items);
    expect(startDeck(start.cards).cards).toHaveLength(3);
  });

  it("puts a missed card a few cards back when it can", () => {
    expect(reinsertAt(10, () => 0)).toBe(3);
    expect(reinsertAt(10, () => 0.999)).toBe(10);
    expect(reinsertAt(1, () => 0)).toBe(1);
    expect(reinsertAt(0, () => 0)).toBe(0);
  });

  it("removes known cards, and stars unknown ones and returns them to the deck", () => {
    const known = deckReducer(start, { type: "known" });
    expect(words(known)).toEqual(["二", "三"]);
    expect(known.known).toBe(1);
    const missed = deckReducer(start, { type: "unknown", position: 2 });
    expect(words(missed)).toEqual(["二", "三", "一"]);
    expect(missed.cards[2]?.starred).toBe(true);
    expect(missed.known).toBe(0);
  });

  it("undoes the last answer once", () => {
    const missed = deckReducer(start, { type: "unknown", position: 1 });
    const undone = deckReducer(missed, { type: "undo" });
    expect(undone).toEqual(start);
    expect(deckReducer(undone, { type: "undo" })).toBe(undone);
  });

  it("returns a card whose answer could not be saved, only once", () => {
    const card = start.cards[0] ?? newWord();
    const known = deckReducer(start, { type: "known" });
    const restored = deckReducer(known, { type: "restore", card });
    expect(words(restored)).toEqual(["二", "三", "一"]);
    expect(restored.known).toBe(0);
    expect(deckReducer(restored, { type: "restore", card })).toBe(restored);
  });
});
