import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

test("wallet shows the starting holdings", async ({ page }) => {
  await signUp(page);
  await page.goto("/wallet");
  await expect(page.getByText("Total balance (paper)")).toBeVisible();
  for (const asset of ["USDT", "BTC", "ETH"]) {
    await expect(page.getByRole("row", { name: new RegExp(`^${asset} `) })).toBeVisible();
  }
});

test("a deposit lands in the funding wallet", async ({ page }) => {
  await signUp(page);
  await page.goto("/wallet");
  await page.getByRole("region", { name: "Deposit" }).getByLabel("Amount").fill("5000");
  await page.getByRole("button", { name: "Add paper money" }).click();
  await expect(page.getByRole("status")).toContainText("added to your funding wallet");
  await page.getByRole("link", { name: /^Funding/ }).click();
  await expect(page.getByRole("row", { name: /^USDT 5,000/ })).toBeVisible();
});

test("a deposit over the limit is rejected", async ({ page }) => {
  await signUp(page);
  await page.goto("/wallet");
  await page.getByRole("region", { name: "Deposit" }).getByLabel("Amount").fill("2000000");
  await page.getByRole("button", { name: "Add paper money" }).click();
  await expect(page.getByText(/limited to/)).toBeVisible();
});

test("a transfer moves money to the earn wallet", async ({ page }) => {
  await signUp(page);
  await page.goto("/wallet");
  const region = page.getByRole("region", { name: "Transfer" });
  await region.getByLabel("Amount").fill("1000");
  await region.getByRole("button", { name: "Transfer" }).click();
  await expect(page.getByRole("status")).toContainText("Moved 1,000 USDT from spot to earn");
  await page.getByRole("link", { name: /^Earn/ }).click();
  await expect(page.getByRole("row", { name: /^USDT 1,000/ })).toBeVisible();
});

test("convert shows an estimate and updates the balance", async ({ page }) => {
  await signUp(page);
  await page.goto("/wallet");
  const region = page.getByRole("region", { name: "Convert" });
  await region.getByLabel("To").selectOption("ETH");
  await region.getByLabel("Amount (USDT)").fill("10000");
  await expect(region.locator("p").filter({ hasText: "You receive about" })).toContainText("ETH");
  await region.getByRole("button", { name: "Convert" }).click();
  await expect(page.getByRole("status")).toContainText("Converted 10,000 USDT to");
});

test("trade and wallet have no horizontal scroll", async ({ page }) => {
  await signUp(page);
  for (const path of ["/trade", "/wallet"]) {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow, path).toBe(false);
  }
});
