import type { Page } from "@playwright/test";

/** Each call uses a new email, so demo accounts never share state between tests. */
export async function signUp(page: Page, name = "Test User") {
  const email = `u${Date.now()}${Math.floor(Math.random() * 1e6)}@example.com`;
  await page.goto("/signup");
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("longenough1");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL(/\/dashboard$/);
}
