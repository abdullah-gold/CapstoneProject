import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

test("a market buy fills and shows in history and wallet", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await page.getByLabel("Order type").selectOption("market");
  await page.getByLabel("Amount").fill("0.001");
  await page.getByRole("button", { name: "Buy BTC" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Bought 0.001 BTC" })).toContainText("Bought 0.001 BTC");
  await expect(page.getByRole("row", { name: /BTC\/USDT.*Buy.*Market.*Filled/ })).toBeVisible();

  await page.goto("/wallet");
  await expect(page.getByRole("row", { name: /^BTC 0\.021/ })).toBeVisible();
});

test("a limit order below the price waits, then can be cancelled", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await page.getByLabel("Limit price").fill("50000");
  await page.getByLabel("Amount").fill("0.001");
  await page.getByRole("button", { name: "Buy BTC" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Order placed" })).toContainText("Order placed");
  await expect(page.getByRole("region", { name: "Open orders" }).getByRole("row", { name: /BTC\/USDT/ })).toBeVisible();

  await page.getByRole("button", { name: /Cancel buy order/ }).click();
  await expect(page.getByText("No open orders.")).toBeVisible();
  await expect(page.getByRole("row", { name: /BTC\/USDT.*Cancelled/ })).toBeVisible();
});

test("not enough funds shows an error", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await page.getByLabel("Order type").selectOption("market");
  await page.getByLabel("Amount").fill("100");
  await page.getByRole("button", { name: "Buy BTC" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Not enough USDT" })).toContainText("Not enough USDT");
});

test("selling more than you own shows an error", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await page.getByRole("button", { name: "Sell", exact: true }).click();
  await page.getByLabel("Order type").selectOption("market");
  await page.getByLabel("Amount").fill("1");
  await page.getByRole("button", { name: "Sell BTC" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Not enough BTC" })).toContainText("Not enough BTC");
});

test("an empty amount is rejected", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await page.getByLabel("Order type").selectOption("market");
  await page.getByRole("button", { name: "Buy BTC" }).click();
  await expect(page.getByText(/Enter an amount greater than 0/)).toBeVisible();
});

test("order book and coin switcher work", async ({ page }) => {
  await signUp(page);
  await page.goto("/trade");
  await expect(page.getByRole("table", { name: "Sell orders (asks)" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Buy orders (bids)" })).toBeVisible();
  await page.getByRole("link", { name: "ETH", exact: true }).click();
  await expect(page).toHaveURL(/symbol=ETH/);
  await expect(page.getByRole("button", { name: "Buy ETH" })).toBeVisible();
});

test("the trade page needs a login", async ({ page }) => {
  await page.goto("/trade");
  await expect(page).toHaveURL(/\/login\?next=%2Ftrade/);
});
