import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { NewWord } from "@/api/types";
import { jsonResponse, mockApi, renderWithProviders } from "@/test/utils";
import { newWord } from "@/test/fixtures";
import { VocabPage } from "./VocabPage";

const saved = () => ({ word: "", state: "unknown", starred: false, updated_at: "" });

function open(words: NewWord[], patch: () => unknown = saved) {
  const { calls } = mockApi({
    "GET /vocab/new": () => words,
    ...Object.fromEntries(words.map((w) => [`PATCH /vocab/${w.word}`, patch])),
  });
  renderWithProviders(<VocabPage />);
  return () =>
    calls
      .filter((c) => c.method === "PATCH")
      .map((c) => [decodeURIComponent(c.url.split("/").pop() ?? ""), c.body]);
}

const progress = () => screen.getByTestId("deck-progress").textContent;

describe("VocabPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("flips by click and by keyboard, and never on the wrong word", async () => {
    open([newWord()]);
    const card = await screen.findByTestId("flashcard");
    expect(card).toHaveAccessibleName("火锅. Show translation");
    await userEvent.click(card);
    expect(card).toHaveAccessibleName("火锅, huǒ guō, hotpot. Show front");
    card.blur();
    await userEvent.keyboard(" ");
    expect(card).toHaveAttribute("data-flipped", "false");
  });

  it("stars a missed word, returns it, and unstars it once it's known", async () => {
    const patches = open([newWord()]);
    await userEvent.click(await screen.findByTestId("flashcard"));
    await userEvent.keyboard("{ArrowLeft}");
    expect(progress()).toBe("1 left · 0 known");
    expect(screen.getByTestId("flashcard")).toHaveAttribute("data-flipped", "false");
    expect(screen.getByRole("button", { name: "Remove star" })).toBeInTheDocument();

    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByText("You know every word in your clips")).toBeInTheDocument();
    await waitFor(() => {
      expect(patches()).toEqual([
        ["火锅", { starred: true }],
        ["火锅", { state: "known" }],
      ]);
    });
  });

  it("removes a star by hand without flipping the card", async () => {
    const patches = open([newWord({ starred: true })]);
    await userEvent.click(await screen.findByRole("button", { name: "Remove star" }));
    expect(screen.getByRole("button", { name: "Add star" })).toBeInTheDocument();
    expect(screen.getByTestId("flashcard")).toHaveAttribute("data-flipped", "false");
    expect(patches()).toEqual([["火锅", { starred: false }]]);
  });

  it("undoes the last answer", async () => {
    const patches = open([newWord({ state: "learning", starred: true })]);
    await screen.findByTestId("flashcard");
    await userEvent.click(screen.getByRole("button", { name: /Know it/ }));
    await userEvent.click(screen.getByRole("button", { name: "Undo last answer" }));
    expect(progress()).toBe("1 left · 0 known");
    expect(screen.getByRole("button", { name: "Remove star" })).toBeInTheDocument();
    await waitFor(() => {
      expect(patches().at(-1)).toEqual(["火锅", { state: "learning", starred: true }]);
    });
  });

  it("puts a word back when saving fails", async () => {
    open([newWord()], () => jsonResponse({ status: 500, title: "Server error" }, 500));
    await screen.findByTestId("flashcard");
    await userEvent.keyboard("{ArrowRight}");
    expect(await screen.findByRole("alert")).toHaveTextContent('Couldn\'t save "火锅"');
    expect(progress()).toBe("1 left · 0 known");
  });

  it("says so when there are no new words", async () => {
    open([]);
    expect(await screen.findByText("No new words")).toBeInTheDocument();
  });
});
