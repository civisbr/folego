import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

export async function freezeForecast(page) {
  const forecast = await (
    await page.request.get("/data/pm25-forecast.json")
  ).json();
  await page.clock.setFixedTime(new Date(`${forecast.issued_on}T15:00:00Z`));
  return forecast;
}

test("real forecast filters, search, chart, region details and list", async ({
  page,
}) => {
  const errors = [];
  const requests = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (request) =>
    requests.push(new URL(request.url()).pathname),
  );
  const forecast = await freezeForecast(page);
  await page.goto("/");
  await expect(page.locator("#total-above")).toHaveText(
    String(forecast.regions.filter((r) => r.pm25.some((v) => v > 15)).length),
  );
  await expect(page.locator("#total-max")).toHaveText(
    `${Math.max(...forecast.regions.flatMap((r) => r.pm25))
      .toFixed(1)
      .replace(".", ",")} µg/m³`,
  );
  await expect(page.locator("#chart svg circle")).toHaveCount(5);
  await page.getByLabel("Estado", { exact: true }).selectOption("RO");
  await expect(page.locator("#snapshot-label")).toContainText("Rondônia");
  await page.getByLabel("Dia da previsão").selectOption("3");
  const row = forecast.regions.find((r) => r.code === "11004");
  // Initial selection is preserved when the selected region belongs to the state.
  await expect(page.locator("#region-pm25")).toHaveText(
    `${row.pm25[3].toFixed(1).replace(".", ",")} µg/m³`,
  );
  await expect(page.locator("#chart svg circle")).toHaveCount(5);
  await page.getByRole("button", { name: "Limpar filtros" }).click();
  await expect(page.getByLabel("Dia da previsão")).toHaveValue("0");
  await page.getByRole("searchbox").fill("Sorocaba");
  await page.locator("#search-results button").first().click();
  await expect(page.locator("#region-title")).toContainText("SOROCABA");
  await page.getByRole("button", { name: "Ver detalhes da região" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.locator("#dialog-content")).toContainText("Sorocaba");
  await page.getByRole("button", { name: "Fechar detalhes" }).click();
  await page.getByRole("button", { name: "Ver lista de regiões" }).click();
  await expect(page.locator("#regions-body tr")).toHaveCount(
    forecast.regions.length,
  );
  await expect(page.locator("#regions-head th")).toHaveCount(7);
  await page.getByLabel("Estado", { exact: true }).selectOption("RO");
  await expect(page.locator("#regions-body tr")).toHaveCount(7);
  for (const state of await page
    .locator("#regions-body td:first-of-type")
    .allTextContents())
    expect(state).toBe("RO");
  await page.locator("#regions-body button").first().click();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Como funciona" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Exposição e associação com a saúde." }),
  ).toBeVisible();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Dados abertos" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Estudo de associação" }),
  ).toBeVisible();
  const download = page.waitForEvent("download");
  await page.locator('a[href$="study.json"][download]').click();
  expect((await download).suggestedFilename()).toBe("study.json");
  await expect(page.locator('a[href$="/forecast.json"]')).toHaveCount(0);
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Sobre", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Uma pergunta testada" }),
  ).toBeVisible();
  expect(requests).not.toContain("/data/forecast.json");
  expect(errors).toEqual([]);
});

test("dashboard has no overflow and passes accessibility with table and dialog", async ({
  page,
}) => {
  await freezeForecast(page);
  await page.goto("/");
  await expect(page.locator("#total-above")).not.toHaveText("—");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByLabel("Estado", { exact: true }).selectOption("RO");
  await page.getByRole("button", { name: "Ver lista de regiões" }).click();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole("button", { name: "Ver detalhes da região" }).click();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test("data failure is visible", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/data/pm25-forecast.json", (route) =>
    route.fulfill({ status: 503, body: "Unavailable" }),
  );
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText(
    "Não foi possível carregar",
  );
  await expect(page.getByRole("searchbox")).toBeDisabled();
  await expect(page.locator("#show-table")).toBeDisabled();
  expect(errors).toEqual([]);
});

test("map renders the local health-region polygons", async ({ page }) => {
  const forecast = await freezeForecast(page);
  await page.goto("/");
  await expect(page.locator("#map")).toHaveAttribute("data-ready", "true", {
    timeout: 20000,
  });
  await expect(page.locator("#map canvas")).toBeVisible();
  await page.getByLabel("Dia da previsão").selectOption("4");
  await expect(page.locator("#map-date")).toHaveText(
    new Date(`${forecast.dates[4]}T12:00:00Z`).toLocaleDateString("pt-BR", {
      timeZone: "UTC",
      weekday: "short",
      day: "2-digit",
      month: "2-digit",
    }),
  );
});

test("region list preserves keyboard focus and keeps row names below its header", async ({
  page,
}) => {
  await freezeForecast(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Ver lista de regiões" }).click();
  await expect(page.locator("#list-title")).toBeFocused();
  const scroll = page.locator(".table-scroll");
  await scroll.evaluate((element) => {
    element.scrollTop = 1950;
  });
  const header = await page.locator("#regions-head th").first().boundingBox();
  const row = await page.locator("#regions-body th").first().boundingBox();
  expect(row.y).toBeLessThan(header.y);
  await scroll.evaluate((element) => {
    element.scrollTop = 0;
  });
  const button = page.locator("#regions-body button").first();
  await button.focus();
  await button.press("Enter");
  await expect(page.locator("#region-title")).toBeFocused();
});
