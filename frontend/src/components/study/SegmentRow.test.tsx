import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderWithProviders } from "@/test/utils";
import { segment } from "@/test/fixtures";
import type { Segment } from "@/api/types";
import { SegmentRow } from "./SegmentRow";

function renderRow(onSelect = vi.fn(), onPlay = vi.fn(), over: Partial<Segment> = {}) {
  renderWithProviders(
    <ol>
      <SegmentRow
        clipId="clip-1"
        segment={{ ...segment(), ...over }}
        active={false}
        selected={false}
        showPinyin
        onPlay={onPlay}
        onSelect={onSelect}
      />
    </ol>,
  );
  return { onSelect, onPlay };
}

describe("SegmentRow", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("colours tokens by vocab state and shows pinyin", () => {
    mockApi({});
    renderRow();
    const tokens = screen.getAllByTestId("token");
    expect(tokens.map((t) => t.dataset.state)).toEqual(["known", "unknown"]);
    expect(screen.getByText("huǒ guō")).toBeInTheDocument();
    expect(screen.getByText("Eat hot pot.")).toBeInTheDocument();
  });

  it("says that a translation is still coming, but not that there is none", () => {
    mockApi({});
    renderRow(undefined, undefined, { translation: null });
    expect(screen.getByText("Translating…")).toBeInTheDocument();
    cleanup();
    renderRow(undefined, undefined, { translation: "" });
    expect(screen.queryByText("Translating…")).not.toBeInTheDocument();
  });

  it("opens the word popover and adds a card", async () => {
    const { calls } = mockApi({ "POST /cards": () => ({ id: "card-1" }) });
    renderRow();
    await userEvent.click(screen.getByRole("button", { name: "火锅" }));
    const dialog = screen.getByRole("dialog", { name: "Word 火锅" });
    expect(dialog).toHaveTextContent("hot pot");
    await userEvent.click(screen.getByRole("button", { name: "Add card" }));
    await screen.findByRole("button", { name: "Card added" });
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      segment_id: "seg-1",
      token_idx: 1,
    });
  });

  it("puts a known word back among the new words and closes the popover", async () => {
    const { calls } = mockApi({ "PATCH /vocab/吃": () => ({ word: "吃", state: "unknown" }) });
    renderRow();
    await userEvent.click(screen.getByRole("button", { name: "吃" }));
    await userEvent.click(screen.getByRole("button", { name: "Back to new words" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const patch = calls.find((c) => c.method === "PATCH");
    expect(patch?.url.endsWith(encodeURIComponent("吃"))).toBe(true);
    expect(patch?.body).toEqual({ state: "unknown" });
  });

  it("edits the segment text", async () => {
    const { calls } = mockApi({ "PATCH /segments/seg-1": () => ({ id: "seg-1" }) });
    renderRow();
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    const input = screen.getByRole("textbox", { name: "Segment text" });
    await userEvent.clear(input);
    await userEvent.type(input, "吃火锅吧。");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ text: "吃火锅吧。" });
    });
  });

  it("plays from the segment start and asks for an explanation", async () => {
    mockApi({});
    const { onSelect, onPlay } = renderRow();
    await userEvent.click(screen.getByRole("button", { name: "Play from 00:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(onPlay).toHaveBeenCalledOnce();
    expect(onSelect).toHaveBeenCalledOnce();
  });
});
