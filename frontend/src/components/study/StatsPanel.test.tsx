import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderWithProviders } from "@/test/utils";
import { StatsPanel } from "./StatsPanel";

describe("StatsPanel", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("marks a new word as known", async () => {
    const { calls } = mockApi({ "PATCH /vocab/火锅": () => ({ word: "火锅", state: "known" }) });
    renderWithProviders(
      <StatsPanel
        analysis={{
          clip_id: "clip-1",
          total_words: 4,
          unique_words: 3,
          known_pct: 25,
          top_unknown: [
            { word: "火锅", pinyin: "huǒ guō", definition: "hot pot", count: 2, score: 1 },
          ],
        }}
      />,
    );
    expect(screen.getByTestId("known-pct")).toHaveTextContent("25%");
    await userEvent.click(screen.getByRole("button", { name: "Mark 火锅 as known" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ state: "known" });
    });
  });
});
