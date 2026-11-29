import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const load = async (page) =>
  (await page.request.get("/data/backtest.json")).json();
const percent = (value) =>
  value === null ? "—" : `${value.toFixed(1).replace(".", ",")}%`;

test("historical evaluation shows real errors, coverage and limitations", async ({
  page,
}) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const report = await load(page);
  await page.goto("/#avaliacao");
  await expect(
    page.getByRole("heading", {
      name: "Até onde conseguimos prever internações?",
    }),
  ).toBeVisible();
  await expect(page).toHaveTitle("Avaliação de internações · Fôlego");
  await expect(
    page.getByText("Avaliação histórica · sem validação operacional", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("navigation").getByRole("link", { name: "Avaliação" }),
  ).toHaveAttribute("aria-current", "page");
  await expect(page.locator("#backtest-scope")).toContainText("413 regiões");
  await expect(page.locator("#backtest-scope")).toContainText(
    "julho a outubro de 2019 a 2025",
  );
  const rows = page
    .getByRole("region", { name: "Tabela dos erros históricos", exact: true })
    .locator("tbody tr");
  await expect(rows).toHaveCount(5);
  const respiratory = report.results.find(
    (row) => row.outcome === "respiratory",
  );
  await expect(rows.first().locator("td").nth(0)).toHaveText(
    percent(respiratory.median_mape_baseline),
  );
  await expect(rows.first().locator("td").nth(1)).toHaveText(
    percent(respiratory.median_mape_forecast),
  );
  await expect(rows.first().locator("td").nth(2)).toHaveText("1,003");
  await expect(page.locator(".backtest-chart svg rect")).toHaveCount(10);
  await expect(page.locator("#backtest-body")).toContainText(
    "não significa 65,4% de precisão nem um intervalo de ±34,6%",
  );
  await expect(page.locator("#backtest-body")).toContainText(
    "não taxas por 100 mil habitantes",
  );
  await expect(page.locator("#backtest-body")).toContainText(
    "meteorologia e SRAG observadas",
  );
  await page
    .getByText("Cobertura e avaliações excluídas", { exact: true })
    .click();
  const coverage = page.getByRole("region", {
    name: "Denominadores da avaliação",
  });
  await expect(coverage.locator("tbody tr").first()).toContainText("2.874");
  await expect(coverage.locator("tbody tr").first()).toContainText("353.502");
  await expect(rows.nth(2).locator("td").last()).toHaveText("411");
  const download = page.waitForEvent("download");
  await page
    .getByRole("link", { name: "Baixar avaliação histórica (JSON)" })
    .click();
  expect((await download).suggestedFilename()).toBe("backtest.json");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  expect(
    (await new AxeBuilder({ page }).include("#content-page").analyze())
      .violations,
  ).toEqual([]);
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "PM2,5 e internações." }),
  ).toBeVisible();
  await page
    .getByRole("link", {
      name: "Veja os erros dos modelos e os limites da avaliação histórica.",
    })
    .click();
  await expect(rows).toHaveCount(5);
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Dados abertos" })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Avaliação de internações",
      exact: true,
    }),
  ).toBeVisible();
  expect(errors).toEqual([]);
});

test("assessment failure leaves the study available and retries on return", async ({
  page,
}) => {
  await page.route("**/data/backtest.json", (route) =>
    route.fulfill({ status: 503, body: "Unavailable" }),
  );
  await page.goto("/#avaliacao");
  await expect(page.locator("#backtest-scope")).toContainText(
    "Não foi possível carregar a avaliação histórica",
  );
  await expect(page.locator("#backtest-body")).toBeEmpty();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo", exact: true })
    .click();
  await expect(page.locator("#study-scope")).toContainText("413 regiões");
  await page.unroute("**/data/backtest.json");
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Avaliação", exact: true })
    .click();
  await expect(page.locator(".backtest-chart svg")).toBeVisible();
});

for (const invalid of ["mode", "metric", "coverage", "design", "duplicate"]) {
  test(`rejects incompatible historical evidence: ${invalid}`, async ({
    page,
  }) => {
    const report = await load(page);
    if (invalid === "mode") report.validated = true;
    if (invalid === "metric") report.results[0].median_mape_forecast = -1;
    if (invalid === "coverage") report.results[0].regions = 1000;
    if (invalid === "design") report.evaluation.total_days = 7;
    if (invalid === "duplicate")
      report.results[0].outcome = report.results[1].outcome;
    await page.route("**/data/backtest.json", (route) =>
      route.fulfill({ json: report }),
    );
    await page.goto("/#avaliacao");
    await expect(page.locator("#backtest-scope")).toContainText(
      "Não foi possível carregar a avaliação histórica",
    );
    await expect(page.locator("#backtest-body")).toBeEmpty();
  });
}

test("unavailable scores are displayed as missing instead of zero", async ({
  page,
}) => {
  const report = await load(page);
  report.results.find(
    (row) => row.outcome === "respiratory",
  ).median_mape_forecast = null;
  await page.route("**/data/backtest.json", (route) =>
    route.fulfill({ json: report }),
  );
  await page.goto("/#avaliacao");
  await expect(
    page
      .getByRole("region", { name: "Tabela dos erros históricos", exact: true })
      .locator("tbody tr")
      .first()
      .locator("td")
      .nth(1),
  ).toHaveText("—");
  await expect(page.locator("#backtest-body")).not.toContainText("NaN");
});

test("leaving a slow evaluation does not overwrite the study page", async ({
  page,
}) => {
  const report = await load(page);
  let resolveRequest;
  const received = new Promise((resolve) => {
    resolveRequest = resolve;
  });
  let finishRequest;
  const release = new Promise((resolve) => {
    finishRequest = resolve;
  });
  await page.route("**/data/backtest.json", async (route) => {
    resolveRequest();
    await release;
    await route.fulfill({ json: report });
  });
  await page.goto("/#avaliacao");
  await received;
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo", exact: true })
    .click();
  finishRequest();
  await expect(page.locator("#study-scope")).toContainText("413 regiões");
  await expect(page.locator("#backtest-body")).toHaveCount(0);
});

for (const ratio of [1, null]) {
  test(`comparison conclusion handles a missing or tied MAE ratio: ${ratio}`, async ({
    page,
  }) => {
    const report = await load(page);
    for (const row of report.results)
      row.median_mae_ratio_forecast_baseline = ratio;
    await page.route("**/data/backtest.json", (route) =>
      route.fulfill({ json: report }),
    );
    await page.goto("/#avaliacao");
    await expect(page.locator("#backtest-body .content-callout")).toContainText(
      ratio === null
        ? "não é possível comparar"
        : "não houve ganho nessa comparação",
    );
    await expect(
      page.locator("#backtest-body .content-callout"),
    ).not.toContainText("acima de 1 em todos");
  });
}

test("an older evaluation request cannot replace a successful return visit", async ({
  page,
}) => {
  const report = await load(page);
  let receivedFirst;
  const firstRequest = new Promise((resolve) => {
    receivedFirst = resolve;
  });
  let finishFirst;
  const release = new Promise((resolve) => {
    finishFirst = resolve;
  });
  let calls = 0;
  await page.route("**/data/backtest.json", async (route) => {
    if (++calls === 1) {
      receivedFirst();
      await release;
      await route.fulfill({ status: 503, body: "Unavailable" });
    } else await route.fulfill({ json: report });
  });
  await page.goto("/#avaliacao");
  await firstRequest;
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo", exact: true })
    .click();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Avaliação", exact: true })
    .click();
  await expect(page.locator(".backtest-chart svg")).toBeVisible();
  const oldResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/data/backtest.json") &&
      response.status() === 503,
  );
  finishFirst();
  await oldResponse;
  await expect(page.locator("#backtest-scope")).toContainText("413 regiões");
  await expect(page.locator("#backtest-scope")).not.toContainText(
    "Não foi possível",
  );
});

for (const sourcePath of [
  "docs/evidence/other-backtest.json",
  "private-report.json",
]) {
  test(`the evidence link follows a public source only: ${sourcePath}`, async ({
    page,
  }) => {
    const report = await load(page);
    report.source.path = sourcePath;
    await page.route("**/data/backtest.json", (route) =>
      route.fulfill({ json: report }),
    );
    await page.goto("/#avaliacao");
    await expect(page.locator(".backtest-chart svg")).toBeVisible();
    const link = page.getByRole("link", {
      name: "Relatório de origem",
      exact: true,
    });
    if (sourcePath.startsWith("docs/evidence/"))
      await expect(link).toHaveAttribute(
        "href",
        `https://github.com/civisbr/folego/blob/main/${sourcePath}`,
      );
    else await expect(link).toHaveCount(0);
  });
}

test("national hospital admissions chart can be explored by month and keyboard", async ({
  page,
}) => {
  const report = await (
    await page.request.get("/data/admissions-history.json")
  ).json();
  await page.goto("/#avaliacao");
  const chart = page.getByRole("region", {
    name: "Série histórica de internações",
  });
  await expect(chart.locator("polyline")).toHaveCount(3);
  await expect(chart).toContainText("9,22 internações");
  await chart.getByLabel("Período exibido").selectOption("11");
  const date = chart.getByRole("slider", { name: "Data de emissão" });
  await date.press("End");
  await expect(date).toHaveAttribute(
    "aria-valuetext",
    "31 de dezembro de 2025",
  );
  await expect(chart.locator("#admissions-reading")).toContainText(
    "4 de janeiro de 2026",
  );
  await expect(chart.locator("dd").first()).toHaveText(
    report.series.at(-1).observed.toLocaleString("pt-BR"),
  );
});

test("hospital admissions chart rejects nonhistorical data independently", async ({
  page,
}) => {
  const report = await (
    await page.request.get("/data/admissions-history.json")
  ).json();
  report.series[0].date = "2027-01-01";
  await page.route("**/data/admissions-history.json", (route) =>
    route.fulfill({ json: report }),
  );
  await page.goto("/#avaliacao");
  await expect(page.locator("#admissions-history")).toContainText(
    "Não foi possível",
  );
  await expect(page.locator("#backtest-scope")).toContainText("413 regiões");
});
