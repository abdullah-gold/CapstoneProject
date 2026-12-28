import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

test("sample cards are labelled and never claim to be live", async ({ page }) => {
  await signUp(page);
  await page.goto("/live");
  await expect(page.getByRole("article").filter({ hasText: "Sample: market watch" })).toContainText("Sample");
  await expect(page.getByRole("article").getByText("Live", { exact: true })).toHaveCount(0);
});

test("a YouTube link can be added and opened safely", async ({ page }) => {
  await signUp(page);
  await page.goto("/live");
  await page.getByLabel("Stream link").fill("https://www.youtube.com/watch?v=abc123");
  await page.getByLabel("Title (optional)").fill("My test stream");
  await page.getByRole("button", { name: "Add stream" }).click();
  await expect(page.getByRole("status")).toContainText("Stream link added");
  const card = page.getByRole("article").filter({ hasText: "My test stream" });
  await expect(card).toContainText("YouTube");
  await expect(card).toContainText("Status unknown");
  const link = card.getByRole("link", { name: /Open stream/ });
  await expect(link).toHaveAttribute("href", "https://www.youtube.com/watch?v=abc123");
  await expect(link).toHaveAttribute("rel", /noopener/);
  await expect(link).toHaveAttribute("target", "_blank");
});

test("links from other sites and unsafe schemes are rejected", async ({ page }) => {
  await signUp(page);
  await page.goto("/live");
  for (const bad of ["https://example.com/stream", "javascript:alert(1)", "http://www.youtube.com/watch?v=1", "https://youtube.com.evil.com/x"]) {
    await page.getByLabel("Stream link").fill(bad);
    await page.getByRole("button", { name: "Add stream" }).click();
    await expect(page.getByText(/Use an https link from YouTube/)).toBeVisible();
  }
});

test("an added link can be removed", async ({ page }) => {
  await signUp(page);
  await page.goto("/live");
  await page.getByLabel("Stream link").fill("https://t.me/somechannel");
  await page.getByLabel("Title (optional)").fill("Removable link");
  await page.getByRole("button", { name: "Add stream" }).click();
  await expect(page.getByRole("article").filter({ hasText: "Removable link" })).toBeVisible();
  await page.getByRole("button", { name: "Remove stream Removable link" }).click();
  await expect(page.getByText("Removable link")).toHaveCount(0);
});

test("the platform filter narrows the cards", async ({ page }) => {
  await signUp(page);
  await page.goto("/live");
  await page.getByRole("navigation", { name: "Filter by platform" }).getByRole("link", { name: "Facebook" }).click();
  await expect(page).toHaveURL(/p=Facebook/);
  await expect(page.getByText("Sample: weekly recap")).toBeVisible();
  await expect(page.getByText("Sample: market watch")).toHaveCount(0);
});

test("live needs a login and has no horizontal scroll", async ({ page }) => {
  await page.goto("/live");
  await expect(page).toHaveURL(/\/login\?next=%2Flive/);
  await signUp(page);
  await page.goto("/live");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
});
