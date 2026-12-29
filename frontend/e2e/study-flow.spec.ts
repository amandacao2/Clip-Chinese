import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));

test("upload a clip, make a card from the transcript and review it", async ({ page, context }) => {
  // Headless Chromium has no permission UI and refuses clipboard writes by default.
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const email = `e2e-${Date.now().toString(36)}@example.com`;

  await page.goto("/register");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("correct horse battery");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Upload a Mandarin clip" })).toBeVisible();

  await page.getByTestId("upload-input").setInputFiles(path.join(here, "fixtures", "demo.wav"));
  await page.getByRole("button", { name: /^Icon/ }).click();
  await page.getByRole("button", { name: "🍜" }).click();
  await page.getByLabel("Name").fill("Dinner plans");
  await page.getByRole("button", { name: "Upload clip" }).click();
  await expect(page).toHaveURL(/\/clips\/[0-9a-f-]+$/);
  await expect(page.getByRole("heading", { name: "🍜 Dinner plans" })).toBeVisible();
  await page.getByRole("link", { name: "Library", exact: true }).click();
  await expect(page.getByTestId("clip-row")).toContainText("Dinner plans");
  await page.getByRole("link", { name: "Dinner plans" }).click();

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

  await page.getByRole("button", { name: "Copy transcript" }).click();
  await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
  const copied = await page.evaluate<string>("navigator.clipboard.readText()");
  expect(copied.split("\n")).toHaveLength(await segments.count());

  // Go through the new words: miss one, then know one.
  await page.getByRole("link", { name: "Vocabulary" }).click();
  const flashcard = page.getByTestId("flashcard");
  const progress = page.getByTestId("deck-progress");
  await expect(progress).toContainText("0 known");
  const left = parseInt((await progress.textContent()) ?? "");
  await flashcard.click();
  await expect(flashcard).toHaveAttribute("data-flipped", "true");
  await page.keyboard.press("ArrowLeft");
  await expect(flashcard).toHaveAttribute("data-flipped", "false");
  await expect(progress).toHaveText(`${String(left)} left · 0 known`);
  await page.keyboard.press("ArrowRight");
  await expect(progress).toHaveText(`${String(left - 1)} left · 1 known`);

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
