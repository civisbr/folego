import { test, expect } from "@playwright/test";

const at = (iso, days) =>
  new Date(Date.parse(`${iso}T15:00:00Z`) + days * 86400000);
const load = async (page) =>
  (await page.request.get("/data/pm25-forecast.json")).json();

test("legacy pm25 route redirects to the forecast dashboard", async ({
  page,
}) => {
  const forecast = await load(page);
  await page.clock.setFixedTime(at(forecast.issued_on, 0));
  await page.goto("/#pm25");
  await expect(page).toHaveURL(/#painel$/);
  await expect(page).toHaveTitle("Painel · Fôlego");
  await expect(page.locator("#pm25-scope")).not.toContainText("Atenção");
  await expect(page.locator("#day option")).toHaveCount(5);
  await expect(
    page.getByRole("heading", {
      name: "Previsão de PM2,5 por região de saúde.",
    }),
  ).toBeVisible();
});

test("late and expired runs never show past values as a current forecast", async ({
  page,
}) => {
  const forecast = await load(page);
  await page.clock.setFixedTime(at(forecast.issued_on, 3));
  await page.goto("/");
  await expect(page.locator("#pm25-scope")).toContainText("tem 3 dias");
  await expect(page.locator("#day option")).toHaveCount(2);
  await expect(page.locator("#day")).toHaveValue("3");
  await expect(page.locator("#chart circle")).toHaveCount(2);
  await page.getByRole("button", { name: "Ver lista de regiões" }).click();
  await expect(page.locator("#regions-head th")).toHaveCount(4);
  await page.clock.setFixedTime(at(forecast.issued_on, 6));
  await page.reload();
  await expect(page.locator("#snapshot-label")).toContainText("já passaram");
  await expect(page.locator("#total-above")).toHaveText("—");
  await expect(page.locator("#day")).toBeDisabled();
  await expect(page.locator("#chart circle")).toHaveCount(0);
  await page.getByRole("button", { name: "Ver lista de regiões" }).click();
  await expect(page.locator("#regions-body tr")).toHaveCount(0);
});

test("forecast day uses UTC minus three at the day boundary", async ({
  page,
}) => {
  const forecast = await load(page);
  const next = new Date(
    Date.parse(`${forecast.issued_on}T00:00:00Z`) + 86400000,
  )
    .toISOString()
    .slice(0, 10);
  await page.clock.setFixedTime(new Date(`${next}T02:59:00Z`));
  await page.goto("/");
  await expect(page.locator("#day option")).toHaveCount(5);
  await page.clock.setFixedTime(new Date(`${next}T03:00:00Z`));
  await page.reload();
  await expect(page.locator("#day option")).toHaveCount(4);
  await expect(page.locator("#day")).toHaveValue("1");
});

for (const invalid of ["mode", "value", "duplicate", "coverage", "date"]) {
  test(`invalid forecast rejected: ${invalid}`, async ({ page }) => {
    const forecast = await load(page);
    await page.clock.setFixedTime(at(forecast.issued_on, 0));
    if (invalid === "mode") forecast.mode = "demonstration";
    if (invalid === "value") forecast.regions[0].pm25[0] = -1;
    if (invalid === "duplicate")
      forecast.regions[1].code = forecast.regions[0].code;
    if (invalid === "coverage") forecast.regions.pop();
    if (invalid === "date") forecast.dates.reverse();
    await page.route("**/data/pm25-forecast.json", (route) =>
      route.fulfill({ json: forecast }),
    );
    await page.goto("/");
    await expect(page.getByRole("alert")).toContainText(
      "Não foi possível carregar",
    );
    await expect(page.locator("#total-above")).toHaveText("—");
  });
}

test("an open dashboard reconciles its selected day after local midnight", async ({
  page,
}) => {
  const forecast = await load(page);
  const next = new Date(
    Date.parse(`${forecast.issued_on}T00:00:00Z`) + 86400000,
  )
    .toISOString()
    .slice(0, 10);
  await page.clock.install({ time: new Date(`${next}T02:59:00Z`) });
  await page.goto("/");
  await expect(page.locator("#day")).toHaveValue("0");
  await page.clock.fastForward(61000);
  await expect(page.locator("#day option")).toHaveCount(4);
  await expect(page.locator("#day")).toHaveValue("1");
  const row = forecast.regions.find((r) => r.code === "11004");
  await expect(page.locator("#region-pm25")).toHaveText(
    `${row.pm25[1].toFixed(1).replace(".", ",")} µg/m³`,
  );
  await page.clock.fastForward(5 * 86400000);
  await expect(page.locator("#day")).toBeDisabled();
  await expect(page.locator("#total-above")).toHaveText("—");
  await expect(page.locator("#chart circle")).toHaveCount(0);
});
