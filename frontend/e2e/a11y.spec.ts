import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { signUp } from "./helpers";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"];

async function check(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const bad = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.help} (${v.nodes.length} nodes, first: ${v.nodes[0]?.target.join(" ")})`);
  expect(bad).toEqual([]);
}

const publicPages = ["/", "/markets", "/price/btc", "/learn", "/learn/glossary", "/news", "/research", "/pricing", "/help", "/login", "/signup"];
const appPages = ["/dashboard", "/price/btc", "/trade", "/wallet", "/community", "/assistant", "/live"];

for (const scheme of ["light", "dark"] as const) {
  test.describe(`${scheme} mode`, () => {
    test.use({ colorScheme: scheme });

    for (const path of publicPages) {
      test(`public ${path} has no serious accessibility violations`, async ({ page }) => {
        await page.goto(path);
        await check(page);
      });
    }

    test("signed-in pages have no serious accessibility violations", async ({ page }) => {
      await signUp(page);
      for (const path of appPages) {
        await page.goto(path);
        await page.waitForLoadState("networkidle");
        await check(page);
      }
    });
  });
}

test("the skip link moves focus to the main content", async ({ page }) => {
  await page.goto("/markets");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
});
