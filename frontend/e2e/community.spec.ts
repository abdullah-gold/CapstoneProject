import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

const unique = (t: string) => `${t} ${Date.now()}${Math.floor(Math.random() * 1e6)}`;

test("the feed shows tiers and the BOT label, and hides flagged posts", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  const post = page.getByRole("article").filter({ hasText: "Weekly exchange report" });
  await expect(post).toContainText("BOT");
  await expect(post).toContainText("Tier 1 · Exchange");
  await expect(page.getByText("Guaranteed 100x returns, message me now!!!")).toHaveCount(0);
});

test("flagged posts can be revealed and are marked", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  await page.getByRole("link", { name: /Show flagged posts/ }).click();
  const flagged = page.getByRole("article").filter({ hasText: "Guaranteed 100x returns, message me now!!!" });
  await expect(flagged).toContainText("Possible spam");
  await expect(page.getByRole("link", { name: "Hide flagged posts" })).toBeVisible();
});

test("a normal post goes live with a sentiment label", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  const text = unique("Bullish on BTC today");
  await page.getByLabel("Share your view").fill(text);
  await page.getByLabel("Coin (optional)").selectOption("BTC");
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Your post is live");
  const mine = page.getByRole("article").filter({ hasText: text });
  await expect(mine).toContainText("@testuser");
  await expect(mine).toContainText("Positive");
  await expect(mine).toContainText("You");
});

test("a spammy post is flagged and hidden", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  const text = unique("Guaranteed 100x returns, dm me");
  await page.getByLabel("Share your view").fill(text);
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("flagged as possible spam");
  await expect(page.getByText(text)).toHaveCount(0);
});

test("an empty post is rejected", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  await page.getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByText(/Write a message between 1 and 500/)).toBeVisible();
});

test("a like can be toggled", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  const like = page.getByRole("button", { name: "Like post by @ExchangeReports" });
  await like.click();
  await expect(like).toHaveAttribute("aria-pressed", "true");
  await like.click();
  await expect(like).toHaveAttribute("aria-pressed", "false");
});

test("the coin filter narrows the feed", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  await page.getByRole("navigation", { name: "Filter by coin" }).getByRole("link", { name: "SOL" }).click();
  await expect(page).toHaveURL(/coin=SOL/);
  await expect(page.getByText("Weekly exchange report")).toBeVisible();
  await expect(page.getByText("ETH looks range-bound")).toHaveCount(0);
});

test("a poll vote shows the results once", async ({ page }) => {
  await signUp(page);
  await page.goto("/community");
  const poll = page.getByRole("region", { name: "Where will Bitcoin close this week?" });
  await poll.getByRole("button", { name: "Higher" }).click();
  await expect(poll).toContainText("Your vote");
  await expect(poll.getByRole("button")).toHaveCount(0);
});

test("community needs a login and has no horizontal scroll", async ({ page }) => {
  await page.goto("/community");
  await expect(page).toHaveURL(/\/login\?next=%2Fcommunity/);
  await signUp(page);
  await page.goto("/community");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
});
