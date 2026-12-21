import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderWithProviders } from "@/test/utils";
import { VocabPage } from "./VocabPage";

const now = new Date().toISOString();

describe("VocabPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("filters by state, changes a word and bulk-marks by HSK", async () => {
    const { calls } = mockApi({
      "GET /vocab": ({ url }) => ({
        items: url.includes("state=known")
          ? [{ word: "你好", state: "known", hsk_level: 1, updated_at: now }]
          : [{ word: "火锅", state: "learning", hsk_level: 5, updated_at: now }],
        next_cursor: null,
      }),
      "GET /cards": () => ({ items: [], next_cursor: null }),
      "PATCH /vocab/火锅": () => ({ word: "火锅", state: "known", hsk_level: 5, updated_at: now }),
      "POST /vocab/bulk": () => ({ updated: 300 }),
    });
    renderWithProviders(<VocabPage />);
    expect(await screen.findByText("火锅")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("State of 火锅"), "known");
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ state: "known" });
    });

    await userEvent.click(screen.getByRole("tab", { name: "Known" }));
    expect(await screen.findByText("你好")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("HSK level"), "3");
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("300 words updated.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/vocab/bulk"))?.body).toEqual({
      state: "known",
      hsk_max_level: 3,
    });
  });
});
