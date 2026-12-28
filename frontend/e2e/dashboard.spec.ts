import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

test("dashboard shows balance, cycle times and the default watchlist", async ({ page }) => {
  await signUp(page);
  await expect(page.getByText("Paper balance")).toBeVisible();
  await expect(page.getByText(/Last update \d{2}:\d{2} UTC/)).toBeVisible();
  for (const name of ["Bitcoin", "Ethereum", "Solana", "NewX"]) {
    await expect(page.getByRole("row", { name: new RegExp(name) })).toBeVisible();
  }
});

test("watchlist remove shows the empty state, and add brings a coin back", async ({ page }) => {
  await signUp(page);
  for (const name of ["Bitcoin", "Ethereum", "Solana", "NewX"]) {
    await page.getByRole("button", { name: `Remove ${name} from watchlist` }).click();
    await expect(page.getByRole("row", { name: new RegExp(name) })).toHaveCount(0);
  }
  await expect(page.getByText(/Your watchlist is empty/)).toBeVisible();

  await page.goto("/price/btc");
  await page.getByRole("button", { name: /Add to watchlist/ }).click();
  await expect(page.getByRole("button", { name: /Remove from watchlist/ })).toBeVisible();
  await page.goto("/dashboard");
  await expect(page.getByRole("row", { name: /Bitcoin/ })).toBeVisible();
});

test("coin page shows forecast, metrics and sentiment when signed in", async ({ page }) => {
  await signUp(page);
  await page.goto("/price/btc");
  await expect(page.getByRole("heading", { name: "Forecast" })).toBeVisible();
  await expect(page.getByText("SMAPE")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Sentiment" })).toBeVisible();
  await expect(page.getByText("Forecast and range")).toHaveCount(0);
  await expect(page.getByRole("img", { name: /next day/ })).toBeVisible();
});

test("horizon tabs switch the forecast", async ({ page }) => {
  await signUp(page);
  await page.goto("/price/btc");
  await page.getByRole("link", { name: "7d" }).click();
  await expect(page).toHaveURL(/h=7d/);
  await expect(page.getByRole("link", { name: "7d" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("img", { name: /next 7 days/ })).toBeVisible();
});

test("signed-in pages have no horizontal scroll", async ({ page }) => {
  await signUp(page);
  for (const path of ["/dashboard", "/price/btc?h=7d"]) {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow, path).toBe(false);
  }
});
