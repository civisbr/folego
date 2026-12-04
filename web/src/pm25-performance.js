import { dayLabel, f1 } from "./pm25.js";

const seriesLabels = {
  observed: "Medição na estação",
  regional: "Previsão regional",
  cell: "Previsão da célula CAMS",
};
const stations = {
  383: ["Irajá · Rio de Janeiro (RJ)", "33005"],
  126593: ["CIC · Curitiba (PR)", "41002"],
  188: ["Leandrinho · Dias d’Ávila (BA)", "29004"],
};
const days = Array.from({ length: 365 }, (_, index) =>
  new Date(Date.UTC(2025, 0, index + 1)).toISOString().slice(0, 10),
);
const number = (value) => Number.isFinite(value) && value >= 0;
const concentration = (value) => (value === null ? "—" : f1(value));
const options = new Intl.DateTimeFormat("pt-BR", {
  timeZone: "UTC",
  month: "long",
});

export const performancePage = () => `
  <h1>Desempenho da previsão de PM2,5</h1>
  <p>Compare as rodadas do CAMS com as medições de três estações em 2025. Em Irajá, julho também tem previsões da célula da grade CAMS mais próxima da estação.</p>
  <div id="pm25-performance" aria-label="Comparação histórica em estações"><p role="status">Carregando comparação…</p></div>
  <p>O MonitorAr publica medições automáticas que podem conter lacunas. A estação mede em um ponto, e a célula do CAMS representa uma área. Os resultados descrevem as estações e o período exibido.</p>
  <p><a href="https://github.com/civisbr/folego/blob/main/docs/estudo-monitorar-pm25.md">Método e cobertura ↗</a> · <a href="${import.meta.env.BASE_URL}data/pm25-performance.json" download>Baixar série histórica (JSON)</a></p>`;

function metrics(rows, key, threshold) {
  let n = 0;
  let absolute = 0;
  let bias = 0;
  let misses = 0;
  let falseAlarms = 0;
  for (const row of rows) {
    const forecast = row[key];
    if (row.observed === null || forecast === null) continue;
    const error = forecast - row.observed;
    n++;
    absolute += Math.abs(error);
    bias += error;
    misses += row.observed >= threshold && forecast < threshold;
    falseAlarms += row.observed < threshold && forecast >= threshold;
  }
  return [
    n,
    n ? f1(absolute / n) : "—",
    n ? f1(bias / n) : "—",
    n ? misses : "—",
    n ? falseAlarms : "—",
  ];
}

export function renderPerformance(section, report) {
  const validSeries = (values) =>
    Array.isArray(values) &&
    values.length === 5 &&
    values.every((value) => value === null || number(value));
  if (
    report?.mode !== "research" ||
    report.validated !== false ||
    !Array.isArray(report.stations) ||
    report.stations.length !== Object.keys(stations).length ||
    new Set(report.stations.map((station) => station?.id)).size !==
      Object.keys(stations).length ||
    !report.stations.every(
      (station) =>
        Object.hasOwn(stations, station?.id) &&
        stations[station.id][1] === station.region &&
        Array.isArray(station.series) &&
        station.series.length === days.length &&
        station.series.every(
          (row, index) =>
            row?.date === days[index] &&
            (row.observed === null || number(row.observed)) &&
            validSeries(row.regional) &&
            validSeries(row.cell),
        ),
    )
  ) {
    throw new Error("Série de desempenho incompatível.");
  }

  section.innerHTML = `
    <div class="admissions-controls">
      <label>Estação <select id="pm25-performance-station">${Object.entries(
        stations,
      )
        .sort(([a], [b]) => Number(a !== "383") - Number(b !== "383"))
        .map(([id, [label]]) => `<option value="${id}">${label}</option>`)
        .join("")}</select></label>
      <label>Antecedência <select id="pm25-performance-lead">${[
        "D0 · próprio dia",
        "D1 · um dia à frente",
        "D2 · dois dias à frente",
        "D3 · três dias à frente",
        "D4 · quatro dias à frente",
      ]
        .map((label, index) => `<option value="${index}">${label}</option>`)
        .join("")}</select></label>
      <label>Período exibido <select id="pm25-performance-period"><option value="all">Ano inteiro</option>
        ${Array.from({ length: 12 }, (_, index) => `<option value="${String(index + 1).padStart(2, "0")}">${options.format(new Date(Date.UTC(2025, index, 1)))}</option>`).join("")}
      </select></label>
      <label>Limiar da comparação <select id="pm25-performance-threshold"><option value="15">15 µg/m³</option><option value="35">35 µg/m³</option></select></label>
    </div>
    <div class="admissions-legend pm25-performance-legend">${Object.entries(
      seriesLabels,
    )
      .map(
        ([key, label]) =>
          `<span><i class="pm25-series-${key}"></i>${label}</span>`,
      )
      .join("")}</div>
    <svg class="admissions-chart pm25-performance-chart" viewBox="0 0 660 260" role="img" aria-label="Comparação histórica de PM2,5 na estação selecionada, em microgramas por metro cúbico. Use o controle de data para consultar os valores."></svg>
    <label class="admissions-scrubber">Data de validade <input id="pm25-performance-day" type="range" min="0" step="1"></label>
    <p id="pm25-performance-reading" aria-live="polite"></p>
    <div class="study-scroll" tabindex="0" role="region" aria-label="Tabela de desempenho por previsão">
      <table class="study-table">
        <caption class="sr-only">Desempenho das previsões de PM2,5 na estação e no período selecionados</caption>
        <thead><tr><th scope="col">Previsão</th><th scope="col">Dias pareados</th><th scope="col">Erro absoluto médio (µg/m³)</th><th scope="col">Viés (µg/m³)</th><th scope="col">Só medição atingiu o limiar</th><th scope="col">Só previsão atingiu o limiar</th></tr></thead>
        <tbody></tbody>
      </table>
    </div>`;

  const chart = section.querySelector("svg");
  const table = section.querySelector("tbody");
  const input = section.querySelector("input");
  const reading = section.querySelector("#pm25-performance-reading");
  const [station, lead, period, threshold] = section.querySelectorAll("select");
  const left = 48;
  const right = 632;
  const bottom = 224;
  const top = 16;
  let keys;
  let rows = [];
  let x;

  function showDay() {
    const index = Number(input.value);
    const row = rows[index];
    input.setAttribute("aria-valuetext", dayLabel(row.date));
    reading.innerHTML =
      `<strong>${dayLabel(row.date)}</strong> · ` +
      keys
        .map((key) => `${seriesLabels[key]} ${concentration(row[key])}`)
        .join(" · ") +
      " µg/m³";
    const marker = chart.querySelector(".pm25-performance-marker");
    marker.setAttribute("x1", x(index));
    marker.setAttribute("x2", x(index));
  }

  function update() {
    const selected = report.stations.find(({ id }) => id === station.value);
    keys = selected.cell ? Object.keys(seriesLabels) : ["observed", "regional"];
    section.querySelector(".pm25-series-cell").parentElement.hidden =
      !selected.cell;
    rows = selected.series
      .filter(
        (row) =>
          period.value === "all" || row.date.slice(5, 7) === period.value,
      )
      .map((row) => ({
        date: row.date,
        observed: row.observed,
        regional: row.regional[Number(lead.value)],
        cell: row.cell[Number(lead.value)],
      }));
    const limit = Number(threshold.value);
    const maximum =
      Math.ceil(
        Math.max(
          limit,
          ...rows.flatMap((row) => keys.map((key) => row[key] ?? 0)),
        ) / 10,
      ) * 10;
    x = (index) => left + (index / (rows.length - 1)) * (right - left);
    const y = (value) => bottom - (value / maximum) * (bottom - top);
    const ticks = [0, maximum / 2, maximum]
      .map(
        (value) =>
          `<line class="pm25-performance-grid" x1="${left}" x2="${right}" y1="${y(value)}" y2="${y(value)}"/><text x="38" y="${y(value) + 4}" text-anchor="end">${value}</text>`,
      )
      .join("");
    const paths = keys
      .map((key) => {
        const points = rows
          .map((row, index) =>
            row[key] === null
              ? ""
              : `${index > 0 && rows[index - 1][key] !== null ? "L" : "M"}${x(index)},${y(row[key])}`,
          )
          .join(" ");
        return `<path class="pm25-series-${key}" d="${points}"/>`;
      })
      .join("");
    chart.innerHTML = `${ticks}
      <line class="pm25-performance-limit" x1="${left}" x2="${right}" y1="${y(limit)}" y2="${y(limit)}"/>
      ${paths}<line class="pm25-performance-marker" y1="${top}" y2="${bottom}"/>
      <text x="${left}" y="249">${dayLabel(rows[0].date)}</text>
      <text x="${right}" y="249" text-anchor="end">${dayLabel(rows.at(-1).date)}</text>`;

    const common = rows.filter((row) => keys.every((key) => row[key] !== null));
    const scores = [
      ["Previsão regional", metrics(rows, "regional", limit)],
      ...(selected.cell
        ? [
            [
              "Previsão regional · mesmos dias da célula",
              metrics(common, "regional", limit),
            ],
            [
              "Previsão da célula · mesmos dias",
              metrics(common, "cell", limit),
            ],
          ]
        : []),
    ];
    table.innerHTML = scores
      .map(
        ([label, values]) =>
          `<tr><th scope="row">${label}</th>${values.map((value) => `<td>${value}</td>`).join("")}</tr>`,
      )
      .join("");
    input.max = rows.length - 1;
    const firstObserved = rows.findIndex((row) => row.observed !== null);
    input.value = Math.max(0, firstObserved);
    showDay();
  }

  for (const filter of [station, lead, period, threshold])
    filter.addEventListener("change", update);
  input.addEventListener("input", showDay);
  update();
}
