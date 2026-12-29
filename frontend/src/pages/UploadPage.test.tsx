import { fireEvent, screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import * as client from "@/api/client";
import { UploadPage } from "./UploadPage";
import { mockApi, renderWithProviders } from "@/test/utils";

afterEach(() => {
  vi.restoreAllMocks();
});

it.each([
  [["a"], "clip page"],
  [["a", "b"], "library"],
])("opens the clip, or the library after a split (%j)", async (ids, target) => {
  mockApi({ "POST /auth/refresh": () => ({ access_token: "t" }) });
  const clips = ids.map((id) => ({ id }));
  vi.spyOn(client, "uploadWithProgress").mockResolvedValue({
    clip: clips[0],
    clips,
  });
  renderWithProviders(
    <Routes>
      <Route index element={<UploadPage />} />
      <Route path="clips" element="library" />
      <Route path="clips/a" element="clip page" />
    </Routes>,
  );
  fireEvent.change(screen.getByTestId("upload-input"), {
    target: { files: [new File(["x"], "a.mp4")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "Upload clip" }));
  expect(await screen.findByText(target)).toBeInTheDocument();
});
