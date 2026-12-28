import { expect, test } from "@playwright/test";
import { signUp } from "./helpers";

test("the assistant needs a login", async ({ page }) => {
  await page.goto("/assistant");
  await expect(page).toHaveURL(/\/login\?next=%2Fassistant/);
});

test("a coin question gets a verdict, findings and the tool calls", async ({ page }) => {
  await signUp(page);
  await page.goto("/assistant");
  await page.getByLabel("Message").fill("How is Bitcoin doing?");
  await page.getByRole("button", { name: "Send" }).click();
  const log = page.getByRole("log", { name: "Conversation" });
  await expect(log).toContainText("Verdict (Strategy)");
  await expect(log).toContainText("not financial advice");
  const activity = page.getByRole("complementary");
  for (const tool of ["get_market", "get_forecast", "get_sentiment"]) {
    await expect(activity).toContainText(tool);
  }
});

test("a question without a coin gets a market briefing", async ({ page }) => {
  await signUp(page);
  await page.goto("/assistant");
  await page.getByLabel("Message").fill("What is the market doing?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("log")).toContainText("Fear and Greed");
  await expect(page.getByRole("complementary")).toContainText("get_market_overview");
});

test("the Risk mode changes the answer", async ({ page }) => {
  await signUp(page);
  await page.goto("/assistant");
  await page.getByRole("button", { name: "Risk", exact: true }).click();
  await page.getByRole("button", { name: "Risk audit for SOL" }).click();
  await expect(page.getByRole("log")).toContainText("Risk level");
});

test("an empty message is rejected", async ({ page }) => {
  await signUp(page);
  await page.goto("/assistant");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Write a message" })).toContainText("Write a message");
});

test("the assistant page has no horizontal scroll", async ({ page }) => {
  await signUp(page);
  await page.goto("/assistant");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow).toBe(false);
});
