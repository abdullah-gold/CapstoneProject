import { expect, test } from "@playwright/test";

const routes = [
  "/markets",
  "/price/btc",
  "/learn",
  "/learn/bitcoin-basics",
  "/learn/glossary",
  "/news",
  "/research",
  "/pricing",
  "/security",
  "/about",
  "/developers",
  "/status",
  "/help",
  "/contact",
  "/legal",
  "/login",
  "/signup",
];

for (const path of routes) {
  test(`${path} has one h1 and no horizontal scroll`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow).toBe(false);
  });
}

test("coin page shows price, locked forecast and links back", async ({ page }) => {
  await page.goto("/price/btc");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Bitcoin");
  await expect(page.getByText("Forecast and range")).toBeVisible();
  await page.getByRole("link", { name: /All markets/ }).click();
  await expect(page).toHaveURL(/\/markets$/);
});

test("unknown coin shows not-found", async ({ page }) => {
  await page.goto("/price/zzzz");
  await expect(page.getByRole("heading", { name: /page not found/i })).toBeVisible();
});

test("markets table links to the coin page", async ({ page }) => {
  await page.goto("/markets");
  await page.getByRole("link", { name: "Solana", exact: true }).click();
  await expect(page).toHaveURL(/\/price\/sol$/);
});

test("help center answers expand", async ({ page }) => {
  await page.goto("/help");
  await page.getByText("Is this real money?").click();
  await expect(page.getByText(/paper trading, so no real funds/i)).toBeVisible();
});
