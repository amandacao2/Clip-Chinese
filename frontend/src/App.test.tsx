import { render, screen } from "@testing-library/react";
import { App } from "./App";
import { jsonResponse } from "./test/utils";

describe("App", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends signed-out users to the sign-in page", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ type: "about:blank", title: "Unauthorized", status: 401 }, 401),
    );
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
