import { expect, test, type Page } from "@playwright/test";
import { signUp } from "./helpers";

async function expectVisibleLogo(page: Page, symbol: string) {
  const logo = page.locator(`img[src="/crypto-logos/${symbol}.svg"]`).first();
  await expect(logo).toBeVisible();
  await expect
    .poll(() => logo.evaluate((img) => (img as HTMLImageElement).complete && (img as HTMLImageElement).naturalWidth > 0))
    .toBe(true);
}

for (const path of ["/", "/markets", "/price/btc", "/learn", "/news", "/login", "/signup"]) {
  test(`${path} loads real crypto logos`, async ({ page }) => {
    await page.goto(path);
    await expectVisibleLogo(page, "btc");
  });
}

test("synthetic demo coins keep their monogram fallback", async ({ page }) => {
  await page.goto("/markets");
  await expect(page.getByRole("row", { name: /Bitcoin/ }).locator('img[src="/crypto-logos/btc.svg"]')).toBeVisible();
  const newx = page.getByRole("row", { name: /NewX/ });
  await expect(newx.locator("img")).toHaveCount(0);
  await expect(newx).toContainText("NEW");
});

test("signed-in sections show real logos", async ({ page }) => {
  await signUp(page);
  await expectVisibleLogo(page, "btc");

  await page.goto("/trade");
  await expect(page.getByRole("link", { name: "ETH", exact: true }).locator('img[src="/crypto-logos/eth.svg"]')).toBeVisible();

  await page.goto("/wallet");
  await expect(page.getByRole("row", { name: /^BTC / }).locator('img[src="/crypto-logos/btc.svg"]')).toBeVisible();

  await page.goto("/community");
  await expect(page.getByRole("link", { name: "BTC", exact: true }).first().locator('img[src="/crypto-logos/btc.svg"]')).toBeVisible();

  await page.goto("/assistant");
  await expect(page.getByRole("button", { name: "How is Bitcoin doing?" }).locator('img[src="/crypto-logos/btc.svg"]')).toBeVisible();

  await page.goto("/live");
  await expect(page.getByRole("article").filter({ hasText: "Sample: market watch" }).locator('img[src="/crypto-logos/btc.svg"]')).toBeVisible();
});
