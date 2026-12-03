import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test("study page shows pooled results from real data", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const study = await (await page.request.get("/data/study.json")).json();
  const strata = study.strata.length;
  await page.goto("/#estudo");
  await expect(
    page.getByRole("heading", { name: "PM2,5 e internações." }),
  ).toBeVisible();
  await expect(page.locator("#study-scope")).toContainText(
    `${study.regions} regiões`,
  );
  await expect(page.locator(".study-headline strong").first()).toHaveText(
    /^\+\d,\d%$/,
  );
  await expect(page.locator(".study-scroll svg rect")).toHaveCount(
    study.strata.filter((s) => s.main).length,
  );
  await expect(page.locator(".study-table tbody tr")).toHaveCount(strata);
  const compared = study.strata.some((s) => s.merra2 && s.spec6);
  await expect(page.locator(".study-shift-row")).toHaveCount(compared ? 6 : 0);
  await expect(page).toHaveTitle("Estudo PM2,5 · Fôlego");
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Painel" })
    .click();
  await expect(page.locator("#dashboard")).toBeVisible();
  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo" })
    .click();
  await expect(page.locator(".study-table tbody tr")).toHaveCount(strata);
  const axe = await new AxeBuilder({ page }).include("#content-page").analyze();
  expect(axe.violations).toEqual([]);
  expect(errors).toEqual([]);
});

test("research page links each historical study to its notebook and report", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Estudos e notebooks" }).click();
  await expect(page).toHaveURL(/#pesquisas$/);
  await expect(page).toHaveTitle("Estudos e notebooks · Fôlego");
  await expect(
    page.getByRole("heading", { name: "Estudos e notebooks", level: 1 }),
  ).toBeVisible();

  const repository = "https://github.com/civisbr/folego/blob/main/";
  const studies = [
    ["habilidade-previsao-pm25", "estudo-habilidade-previsao-pm25"],
    ["monitorar-pm25-2025", "estudo-monitorar-pm25"],
    ["atlas-exposicao", "atlas-exposicao"],
    ["transporte-fumaca", "transporte-fumaca"],
    ["calor-pm25-internacoes", "calor-pm25-internacoes"],
  ];
  const cards = page.locator("#content-page").getByRole("article");
  await expect(cards).toHaveCount(studies.length);
  for (const [index, [notebook, report]] of studies.entries()) {
    const card = cards.nth(index);
    await expect(
      card.getByRole("link", { name: /^Abrir notebook/ }),
    ).toHaveAttribute("href", repository + "notebooks/" + notebook + ".ipynb");
    await expect(
      card.getByRole("link", { name: /^Ler relatório/ }),
    ).toHaveAttribute("href", repository + "docs/" + report + ".md");
  }
  const axe = await new AxeBuilder({ page }).include("#content-page").analyze();
  expect(axe.violations).toEqual([]);

  await page
    .getByRole("navigation")
    .getByRole("link", { name: "Estudo" })
    .click();
  await page.getByRole("link", { name: /estudos e notebooks/ }).click();
  await expect(cards).toHaveCount(studies.length);
});
