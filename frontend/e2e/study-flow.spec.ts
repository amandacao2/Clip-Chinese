import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));

test("upload a clip, make a card from the transcript and review it", async ({ page }) => {
  const email = `e2e-${Date.now().toString(36)}@example.com`;

  await page.goto("/register");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("correct horse battery");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Your clips" })).toBeVisible();

  await page.getByTestId("upload-input").setInputFiles(path.join(here, "fixtures", "demo.wav"));
  await expect(page).toHaveURL(/\/clips\/[0-9a-f-]+$/);

  // The worker processes the clip; the page polls until the transcript appears.
  const segments = page.getByTestId("segment");
  await expect(segments.first()).toBeVisible({ timeout: 90_000 });

  const word = segments.first().locator('[data-testid="token"][data-state="unknown"]').first();
  const text = (await word.textContent()) ?? "";
  await word.click();
  const popover = page.getByRole("dialog", { name: `Word ${text}` });
  await popover.getByRole("button", { name: "Add card" }).click();
  await expect(popover.getByRole("button", { name: "Card added" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Mark another word as known by hand.
  const next = segments.first().locator('[data-testid="token"][data-state="unknown"]').first();
  const known = (await next.textContent()) ?? "";
  await next.click();
  await page.getByRole("button", { name: "Mark as known", exact: true }).click();
  await expect(
    segments.first().locator('[data-state="known"]').filter({ hasText: known }).first(),
  ).toBeVisible();

  await page.getByRole("button", { name: "Copy transcript" }).click();
  await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();

  await page.getByRole("link", { name: /^Review/ }).click();
  const card = page.getByTestId("review-card");
  await expect(card.locator("mark")).toHaveText(text);
  await page.keyboard.press("Space");
  await expect(card).toContainText(text);
  await page.keyboard.press("3");
  await expect(page.getByText("Done! 1 reviews.")).toBeVisible();

  await page.getByRole("button", { name: /All cards/ }).click();
  await expect(page.getByTestId("card-row").filter({ hasText: text })).toBeVisible();
});
