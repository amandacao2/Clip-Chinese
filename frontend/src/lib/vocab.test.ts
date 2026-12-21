import { activeSegmentIndex } from "./vocab";

const segs = [
  { start_ms: 0, end_ms: 1000 },
  { start_ms: 1500, end_ms: 3000 },
  { start_ms: 3000, end_ms: 4000 },
];

describe("activeSegmentIndex", () => {
  it.each([
    [0, 0],
    [999, 0],
    [1200, -1],
    [1500, 1],
    [3000, 2],
    [5000, -1],
  ])("at %i ms is %i", (ms, expected) => {
    expect(activeSegmentIndex(segs, ms)).toBe(expected);
  });

  it("handles an empty transcript", () => {
    expect(activeSegmentIndex([], 10)).toBe(-1);
  });
});
