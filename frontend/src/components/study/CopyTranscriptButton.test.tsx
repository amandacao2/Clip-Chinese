import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { segment } from "@/test/fixtures";
import { CopyTranscriptButton } from "./CopyTranscriptButton";

const segments = [segment(), segment({ id: "seg-2", idx: 1, text: "我饿了。" })];

describe("CopyTranscriptButton", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("copies only the Chinese text, one line per segment", async () => {
    const user = userEvent.setup();
    render(<CopyTranscriptButton segments={segments} />);
    await user.click(screen.getByRole("button", { name: "Copy transcript" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe("吃火锅。\n我饿了。");
  });

  it("says so when the browser refuses", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    render(<CopyTranscriptButton segments={segments} />);
    await user.click(screen.getByRole("button", { name: "Copy transcript" }));
    expect(await screen.findByRole("button", { name: "Couldn't copy" })).toBeInTheDocument();
  });
});
