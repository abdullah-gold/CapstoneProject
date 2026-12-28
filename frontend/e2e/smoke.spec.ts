import { expect, test } from "@playwright/test";

test("home renders the shell and the disclaimer", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: /CryptoVerse/i }).first()).toBeVisible();
  await expect(page.getByText(/financial advice/i).first()).toBeVisible();
});

test("theme toggle switches and persists after reload", async ({ page }) => {
  await page.goto("/");
  const html = page.locator("html");
  const wasDark = ((await html.getAttribute("class")) ?? "").includes("dark");
  await page.getByRole("button", { name: /mode/i }).click();
  await expect(html).toHaveClass(wasDark ? /^(?!.*dark).*$/ : /dark/);
  await page.reload();
  const isDark = ((await html.getAttribute("class")) ?? "").includes("dark");
  expect(isDark).toBe(!wasDark);
});

for (const path of ["/", "/markets"]) {
  test(`no horizontal scroll on ${path}`, async ({ page }) => {
    await page.goto(path);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(overflow).toBe(false);
  });
}

test("an unknown route shows the not-found page", async ({ page }) => {
  await page.goto("/this-page-does-not-exist");
  await expect(page.getByRole("heading", { name: /page not found/i })).toBeVisible();
});
