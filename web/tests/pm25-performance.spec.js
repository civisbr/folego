import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("compares PM2,5 only on matched days and switches stations", async ({
  page,
}) => {
  await page.goto("/");
  await page
    .getByRole("link", { name: "Comparar previsão e medições" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Desempenho da previsão de PM2,5" }),
  ).toBeVisible();
  const table = page.getByRole("table", { name: /Desempenho das previsões/ });
  await expect(
    table.getByRole("row", { name: /^Previsão regional 321/ }),
  ).toBeVisible();
  await page.getByLabel("Período exibido").selectOption("07");
  await expect(
    table.getByRole("row", {
      name: /^Previsão da célula · mesmos dias 31 12,8/,
    }),
  ).toBeVisible();
  await page.getByLabel("Antecedência").selectOption("4");
  await expect(
    table.getByRole("row", { name: /^Previsão da célula · mesmos dias 27/ }),
  ).toBeVisible();
  const day = page.getByRole("slider", { name: "Data de validade" });
  await day.focus();
  await day.press("End");
  await expect(day).toHaveAttribute("aria-valuetext", /31\/07/);
  await page
    .getByRole("combobox", { name: "Estação", exact: true })
    .selectOption("126593");
  await page.getByLabel("Período exibido").selectOption("all");
  await page.getByLabel("Antecedência").selectOption("0");
  await expect(
    table.getByRole("row", { name: /^Previsão regional 335 3,4/ }),
  ).toBeVisible();
  await expect(
    table.getByRole("row", { name: /Previsão da célula/ }),
  ).toHaveCount(0);
  const axe = await new AxeBuilder({ page }).include("#content-page").analyze();
  expect(axe.violations).toEqual([]);
});
