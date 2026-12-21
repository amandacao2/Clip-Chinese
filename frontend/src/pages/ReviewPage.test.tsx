import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi, renderWithProviders } from "@/test/utils";
import { dueCard } from "@/test/fixtures";
import { ReviewPage } from "./ReviewPage";

describe("ReviewPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reveals with space and grades with number keys", async () => {
    const cards = [
      dueCard(),
      dueCard({
        id: "card-2",
        word: "饿",
        sentence: "我饿了。",
        highlight_start: 1,
        highlight_end: 2,
      }),
    ];
    const { calls } = mockApi({
      "GET /reviews/due": () => ({ due_count: 2, total: 5, cards }),
      "POST /reviews/card-1": () => ({ next_due: new Date().toISOString() }),
      "POST /reviews/card-2": () => ({ next_due: new Date().toISOString() }),
    });
    renderWithProviders(<ReviewPage />);
    expect(await screen.findByText("火锅", { selector: "mark" })).toBeInTheDocument();
    expect(screen.queryByText("hot pot")).not.toBeInTheDocument();

    await userEvent.keyboard("3");
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);

    await userEvent.keyboard(" ");
    expect(screen.getByText("hot pot")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Good/ })).toHaveTextContent("10m");

    await userEvent.keyboard("3");
    expect(await screen.findByText("饿", { selector: "mark" })).toBeInTheDocument();
    const post = calls.find((c) => c.url.endsWith("/reviews/card-1"));
    expect(post?.body).toMatchObject({ rating: "good" });

    await userEvent.keyboard(" ");
    await userEvent.click(screen.getByRole("button", { name: /Easy/ }));
    expect(await screen.findByText("Done! 2 reviews.")).toBeInTheDocument();
    expect(screen.getByText("5 cards in your deck.")).toBeInTheDocument();
  });

  it("requeues cards graded Again", async () => {
    mockApi({
      "GET /reviews/due": () => ({ due_count: 1, total: 1, cards: [dueCard()] }),
      "POST /reviews/card-1": () => ({ next_due: new Date().toISOString() }),
    });
    renderWithProviders(<ReviewPage />);
    await screen.findByTestId("review-card");
    await userEvent.keyboard(" ");
    await userEvent.keyboard("1");
    await waitFor(() => {
      expect(screen.getByTestId("remaining")).toHaveTextContent("1 left · 1 reviewed");
    });
    expect(screen.queryByText("hot pot")).not.toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /reviews/due": () => ({ due_count: 0, total: 0, cards: [] }) });
    renderWithProviders(<ReviewPage />);
    expect(await screen.findByText("Nothing due right now.")).toBeInTheDocument();
  });
});
