import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const at = (iso, days) =>
  new Date(Date.parse(`${iso}T15:00:00Z`) + days * 86400000);

test("pm25 page shows the daily CAMS forecast per region", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const forecast = await (
    await page.request.get("/data/pm25-forecast.json")
  ).json();
  await page.clock.setFixedTime(at(forecast.issued_on, 0));
  await page.goto("/#pm25");
  await expect(
    page.getByRole("heading", { name: "PM2,5 nos próximos 5 dias." }),
  ).toBeVisible();
  const rows = page.locator(".study-table tbody tr");
  await expect(rows).toHaveCount(forecast.regions.length);
  await expect(page.locator(".study-table thead th")).toHaveCount(7);
  await expect(page.locator("#pm25-scope")).not.toContainText("Atenção");
  await expect(page).toHaveTitle("Previsão PM2,5 · Fôlego");
  const state = page.locator("#pm25-state");
  const first = await state.locator("option").nth(1).getAttribute("value");
  await state.selectOption(first);
  await expect(page.locator("#pm25-state")).toBeFocused();
  for (const uf of await rows.locator("td:first-of-type").allTextContents())
    expect(uf).toBe(first);
  const axe = await new AxeBuilder({ page }).include("#content-page").analyze();
  expect(axe.violations).toEqual([]);
  expect(errors).toEqual([]);
});

test("a late run hides past days and says how old it is", async ({ page }) => {
  const forecast = await (
    await page.request.get("/data/pm25-forecast.json")
  ).json();
  await page.clock.setFixedTime(at(forecast.issued_on, 3));
  await page.goto("/#pm25");
  await expect(page.locator("#pm25-scope")).toContainText("tem 3 dias");
  await expect(page.locator(".study-table thead th")).toHaveCount(4);
  await page.clock.setFixedTime(at(forecast.issued_on, 6));
  await page.reload();
  await expect(page.locator("#pm25-body")).toContainText("já passaram");
});
