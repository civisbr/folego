const METHODS = [
  ["observed", "Observado"],
  ["seasonal", "Referência sazonal"],
  ["model", "Modelo de árvores"],
];
const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
const shortDate = new Intl.DateTimeFormat("pt-BR", {
  day: "2-digit",
  month: "2-digit",
  timeZone: "UTC",
});
const fullDate = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "long",
  timeZone: "UTC",
});
const dayAt = (index) => new Date(Date.UTC(2025, 0, 1 + index));
const validNumber = (value) => Number.isFinite(value) && value >= 0;

export function renderAdmissionsHistory(section, report) {
  if (
    report?.kind !== "admissions_history" ||
    report.schema_version !== "1.0" ||
    report.mode !== "research" ||
    report.validated !== false ||
    report.regions !== 439 ||
    report.horizon_days !== 5 ||
    report.metrics_scope !== "region_issue" ||
    report.region_issue_pairs !== 439 * 365 ||
    ![report.mape_positive_totals, report.mape_excluded_zero].every(
      (value) => Number.isInteger(value) && value >= 0,
    ) ||
    report.mape_positive_totals + report.mape_excluded_zero !==
      report.region_issue_pairs ||
    !Array.isArray(report.series) ||
    report.series?.length !== 365 ||
    !report.series.every(
      (row, i) =>
        row?.date === dayAt(i).toISOString().slice(0, 10) &&
        Number.isInteger(row.observed) &&
        row.observed >= 5 &&
        METHODS.every(([key]) => validNumber(row[key])),
    ) ||
    !["seasonal", "model"].every(
      (key) =>
        ["mae", "mape", "coverage_80", "mean_interval_width_80"].every(
          (metric) => validNumber(report.metrics?.[key]?.[metric]),
        ) && report.metrics[key].coverage_80 <= 1,
    )
  )
    throw new Error("Série histórica incompatível.");

  const { series, metrics } = report;
  const months = Array.from({ length: 12 }, (_, i) =>
    new Intl.DateTimeFormat("pt-BR", { month: "long", timeZone: "UTC" }).format(
      new Date(Date.UTC(2025, i, 1)),
    ),
  );
  section.innerHTML = `
    <h2>Internações respiratórias em 2025</h2>
    <p>Em cada data de emissão, o gráfico soma as internações do SUS daquele dia e dos quatro seguintes nas 439 regiões de saúde. As curvas comparam o total observado com as estimativas do teste retrospectivo.</p>
    <div class="admissions-controls">
      <label>Período exibido <select id="admissions-period"><option value="all">Ano inteiro</option>${months.map((month, i) => `<option value="${i}">${month}</option>`).join("")}</select></label>
    </div>
    <div class="admissions-legend">${METHODS.map(([key, label]) => `<span><i class="admissions-${key}"></i>${label}</span>`).join("")}</div>
    <svg class="admissions-chart" viewBox="0 0 640 280" role="img" aria-label="Série histórica nacional de internações em janelas de cinco dias. Use o controle de data para consultar os valores."></svg>
    <label class="admissions-scrubber">Data de emissão <input id="admissions-day" type="range" step="1"></label>
    <div id="admissions-reading" class="admissions-reading" aria-live="polite"></div>
    <h3>Erro em cada região</h3>
    <p>Em todo o teste de 2025, o erro absoluto médio por região e janela foi de <strong>${decimal.format(metrics.seasonal.mae)} internações</strong> para a referência sazonal e <strong>${decimal.format(metrics.model.mae)}</strong> para o modelo de árvores. O erro percentual médio foi de ${decimal.format(metrics.seasonal.mape)}% e ${decimal.format(metrics.model.mape)}%, respectivamente, entre as ${number.format(report.mape_positive_totals)} janelas com internações observadas. Janelas consecutivas compartilham quatro dias.</p>
    <p>A faixa nominal de 80% do modelo incluiu o total observado em ${decimal.format(metrics.model.coverage_80 * 100)}% das janelas regionais. A faixa da referência cobriu ${decimal.format(metrics.seasonal.coverage_80 * 100)}% e foi mais larga em média. O gráfico mostra estimativas pontuais nacionais.</p>
    <p>Uma nova janela pode ser estimada a cada dia. Nesta avaliação, o histórico do SIH usa seis meses de maturação simulada. A disponibilidade dos dados na época ainda precisa ser verificada para uso operacional.</p>
    <p><a href="${import.meta.env.BASE_URL}data/admissions-history.json" download>Baixar série nacional de 2025 (JSON)</a> · <a href="https://github.com/civisbr/folego/blob/main/docs/modelo-internacoes-ml.md">Protocolo e resultados completos</a></p>`;

  const chart = section.querySelector("svg");
  const period = section.querySelector("select");
  const input = section.querySelector("input");
  const reading = section.querySelector("#admissions-reading");
  const left = 66,
    right = 616,
    top = 14,
    bottom = 236;
  const maximum =
    Math.ceil(
      Math.max(...series.flatMap((row) => METHODS.map(([key]) => row[key]))) /
        5000,
    ) * 5000;
  const y = (value) => bottom - (value / maximum) * (bottom - top);
  let first, last;
  const x = (i) => left + ((i - first) / (last - first)) * (right - left);

  function showDay() {
    const i = Number(input.value);
    const day = series[i];
    const label = fullDate.format(dayAt(i));
    input.setAttribute("aria-valuetext", label);
    reading.innerHTML = `<strong>${label}</strong> · Janela até ${fullDate.format(dayAt(i + 4))}<dl>${METHODS.map(([key, name]) => `<div><dt>${name}</dt><dd>${number.format(day[key])}</dd></div>`).join("")}</dl>`;
    const marker = chart.querySelector("line.admissions-marker");
    marker.setAttribute("x1", x(i));
    marker.setAttribute("x2", x(i));
    METHODS.forEach(([key]) => {
      const dot = chart.querySelector(`circle.admissions-${key}`);
      dot.setAttribute("cx", x(i));
      dot.setAttribute("cy", y(day[key]));
    });
  }

  function showPeriod() {
    const month = Number(period.value);
    first =
      period.value === "all"
        ? 0
        : series.findIndex((_, i) => dayAt(i).getUTCMonth() === month);
    last =
      period.value === "all"
        ? 364
        : first + new Date(Date.UTC(2025, month + 1, 0)).getUTCDate() - 1;
    input.min = first;
    input.max = last;
    input.value = Math.round((first + last) / 2);
    const grid = Array.from({ length: 5 }, (_, i) => {
      const value = (maximum * i) / 4;
      return `<line x1="${left}" x2="${right}" y1="${y(value)}" y2="${y(value)}"/><text x="${left - 8}" y="${y(value) + 5}" text-anchor="end">${number.format(value)}</text>`;
    }).join("");
    const labels = Array.from({ length: 5 }, (_, i) => {
      const day = Math.round(first + ((last - first) * i) / 4);
      return `<text x="${x(day)}" y="263" text-anchor="middle">${shortDate.format(dayAt(day))}</text>`;
    }).join("");
    chart.innerHTML = `<g class="admissions-grid">${grid}${labels}</g>${METHODS.map(
      ([key]) =>
        `<polyline class="admissions-${key}" points="${series
          .slice(first, last + 1)
          .map((row, i) => `${x(first + i)},${y(row[key])}`)
          .join(" ")}"/>`,
    ).join(
      "",
    )}<line class="admissions-marker" y1="${top}" y2="${bottom}"/>${METHODS.map(([key]) => `<circle class="admissions-${key}" r="4"/>`).join("")}`;
    showDay();
  }

  period.addEventListener("change", showPeriod);
  input.addEventListener("input", showDay);
  chart.addEventListener("click", (event) => {
    const rect = chart.getBoundingClientRect();
    const fraction =
      (((event.clientX - rect.left) / rect.width) * 640 - left) /
      (right - left);
    input.value = Math.round(first + fraction * (last - first));
    showDay();
  });
  showPeriod();
}
