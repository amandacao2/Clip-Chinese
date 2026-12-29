import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as client from "@/api/client";
import type { ClipAccepted } from "@/api/types";
import { UploadDropzone } from "./UploadDropzone";
import { lastEmoji } from "@/lib/emoji";
import { validateFile } from "@/lib/upload";
import { mockApi, renderWithProviders } from "@/test/utils";

const MB = 1024 * 1024;

function fileOf(name: string, size: number): File {
  const file = new File(["x"], name);
  Object.defineProperty(file, "size", { value: size });
  return file;
}

function pick(file: File) {
  fireEvent.change(screen.getByTestId("upload-input"), { target: { files: [file] } });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("validateFile", () => {
  it("accepts supported media and rejects others", () => {
    expect(validateFile(new File(["x"], "a.mp4"))).toBeNull();
    expect(validateFile(new File(["x"], "a.M4A"))).toBeNull();
    expect(validateFile(new File(["x"], "a.txt"))).toMatch(/mp4/);
    expect(validateFile(new File([], "a.wav"))).toMatch(/empty/);
    expect(validateFile(fileOf("a.mp4", 399 * MB))).toBeNull();
    expect(validateFile(fileOf("a.mp4", 401 * MB))).toMatch(/400 MB/);
  });
});

describe("lastEmoji", () => {
  it("finds whole emoji and ignores other text", () => {
    expect(lastEmoji("abc 7")).toBeNull();
    expect(lastEmoji("🍜👨‍👩‍👧")).toBe("👨‍👩‍👧");
    expect(lastEmoji("🇨🇳")).toBe("🇨🇳");
    expect(lastEmoji("❤️ x")).toBe("❤️");
  });
});

describe("UploadDropzone", () => {
  it("shows a validation error without uploading", () => {
    renderWithProviders(<UploadDropzone />);
    pick(new File(["hi"], "notes.txt", { type: "text/plain" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/mp4/);
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
  });

  it("uploads with the chosen name and icon", async () => {
    mockApi({ "POST /auth/refresh": () => ({ access_token: "t" }) });
    const accepted = { clip: { id: "c1" }, clips: [{ id: "c1" }] } as ClipAccepted;
    const send = vi.spyOn(client, "uploadWithProgress").mockResolvedValue(accepted);
    const onUploaded = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(<UploadDropzone onUploaded={onUploaded} />);

    pick(new File(["x"], "IMG_0042.mp4"));
    const name = screen.getByLabelText("Name");
    expect(name).toHaveValue("IMG_0042");
    expect(send).not.toHaveBeenCalled();
    await user.clear(name);
    await user.type(name, "Hot pot night");
    await user.click(screen.getByRole("button", { name: /^Icon 🎬/ }));
    await user.click(screen.getByRole("button", { name: "🍜" }));
    await user.click(screen.getByRole("button", { name: "Upload clip" }));

    await waitFor(() => {
      expect(onUploaded).toHaveBeenCalledWith(accepted);
    });
    const form = send.mock.calls[0]?.[1];
    expect(form?.get("title")).toBe("Hot pot night");
    expect(form?.get("emoji")).toBe("🍜");
  });

  it("says when a file will be split, and can be cancelled", async () => {
    renderWithProviders(<UploadDropzone />);
    pick(fileOf("long.mp3", 200 * MB));
    expect(screen.queryByText(/two clips/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    pick(fileOf("long.mp3", 201 * MB));
    expect(screen.getByText(/split in half and saved as two clips/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Icon 🎧/ })).toBeInTheDocument();
  });
});
