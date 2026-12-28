import { expect, test } from "@playwright/test";

test("home shows demo badge and snapshot tabs switch", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Demo data").first()).toBeVisible();
  await page.getByRole("button", { name: "Stocks" }).click();
  await expect(page.getByText("NVIDIA")).toBeVisible();
});

test("explore card shows new listings", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "New on CryptoVerse" }).click();
  await expect(page.getByText("Pepe 2.0")).toBeVisible();
});

test("learn article opens and closes with Escape", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /Bitcoin basics/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("markets search and filters work", async ({ page }) => {
  await page.goto("/markets");
  await page.getByLabel("Search coins").fill("sol");
  await expect(page.getByRole("row", { name: /Solana/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Bitcoin/ })).toHaveCount(0);
  await page.getByLabel("Search coins").fill("zzz");
  await expect(page.getByText("No coins match your search.")).toBeVisible();
  await page.getByLabel("Search coins").fill("");
  await page.getByRole("button", { name: "Losers" }).click();
  await expect(page.getByRole("row", { name: /Pepe 2.0/ })).toBeVisible();
});

test("signup form from home passes the email on", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Email address").fill("test@example.com");
  await page.getByRole("button", { name: "Sign up" }).last().click();
  await expect(page).toHaveURL(/\/signup\?email=test%40example\.com/);
});
