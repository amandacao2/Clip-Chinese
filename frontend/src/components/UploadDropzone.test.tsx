import { fireEvent, screen } from "@testing-library/react";
import { UploadDropzone } from "./UploadDropzone";
import { validateFile } from "@/lib/upload";
import { renderWithProviders } from "@/test/utils";

describe("validateFile", () => {
  it("accepts supported media and rejects others", () => {
    expect(validateFile(new File(["x"], "a.mp4"))).toBeNull();
    expect(validateFile(new File(["x"], "a.M4A"))).toBeNull();
    expect(validateFile(new File(["x"], "a.txt"))).toMatch(/mp4/);
    expect(validateFile(new File([], "a.wav"))).toMatch(/empty/);
  });
});

describe("UploadDropzone", () => {
  it("shows a validation error without uploading", () => {
    const open = vi.spyOn(XMLHttpRequest.prototype, "open");
    renderWithProviders(<UploadDropzone />);
    fireEvent.change(screen.getByTestId("upload-input"), {
      target: { files: [new File(["hi"], "notes.txt", { type: "text/plain" })] },
    });
    expect(screen.getByRole("alert")).toHaveTextContent(/mp4/);
    expect(open).not.toHaveBeenCalled();
  });
});
