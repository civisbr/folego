// Daily CAMS PM2.5 forecast per health region. Only the forecast itself is shown: the
// backtest found no gain from turning it into an admissions forecast.
const GUIDELINE = 15;

const escape = (text) =>
  String(text).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const f1 = (x) => x.toFixed(1).replace(".", ",");
const dayLabel = (iso) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("pt-BR", {
    timeZone: "UTC",
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  });

export const pm25Page = () =>
  `<div class="eyebrow">PREVISÃO CAMS · PESQUISA, NÃO VALIDADA</div><h1>PM2,5 nos próximos 5 dias.</h1><p>Previsão diária do Copernicus/CAMS (rodada das 00 UTC), ponderada pela população de cada região de saúde. É a previsão de poluição, não de internações: nos testes de 2019 a 2025, acrescentar o PM2,5 não melhorou a previsão de internações.</p><p id="pm25-scope" class="study-muted">Carregando previsão…</p><div id="pm25-body"></div>`;

function valid(forecast) {
  if (forecast.mode !== "research" || forecast.validated !== false)
    throw new Error("A previsão precisa vir marcada como pesquisa.");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(forecast.issued_on))
    throw new Error("Data de emissão inválida.");
  if (
    forecast.dates.length !== 5 ||
    !forecast.dates.every((d) => /^\d{4}-\d{2}-\d{2}$/.test(d))
  )
    throw new Error("Datas da previsão inválidas.");
  for (const r of forecast.regions)
    if (r.pm25.length !== 5 || !r.pm25.every(Number.isFinite))
      throw new Error("Região com previsão inválida.");
}

// Days are local (UTC−3), like the forecast's own days.
const localToday = () =>
  new Date(Date.now() - 3 * 3600000).toISOString().slice(0, 10);

export function renderPm25(forecast, geography, state = "", focus = false) {
  valid(forecast);
  const names = new Map(
    geography.features.map((f) => [f.properties.code, f.properties]),
  );
  // A late run would otherwise headline days that are already over.
  const today = localToday();
  const shown = forecast.dates
    .map((d, k) => [d, k])
    .filter(([d]) => d >= today)
    .map(([, k]) => k);
  const dates = shown.map((k) => forecast.dates[k]);
  const regions = forecast.regions
    .map((r) => {
      const days = shown.map((k) => r.pm25[k]);
      return {
        code: r.code,
        days,
        props: names.get(r.code) || { name: r.code, state: "" },
        max: Math.max(...days),
      };
    })
    .filter((r) => !state || r.props.state === state)
    .sort((a, b) => b.max - a.max);
  const above = regions.filter((r) => r.max > GUIDELINE).length;
  const states = [
    ...new Set([...names.values()].map((p) => p.state).filter(Boolean)),
  ].sort();
  const issued = new Date(`${forecast.issued_on}T12:00:00Z`).toLocaleDateString(
    "pt-BR",
    { timeZone: "UTC" },
  );
  // A failed daily run leaves the last forecast up; its age has to be visible.
  const age = Math.round(
    (Date.parse(`${today}T00:00:00Z`) -
      Date.parse(`${forecast.issued_on}T00:00:00Z`)) /
      86400000,
  );
  const stale =
    age > 1
      ? ` Atenção: esta rodada tem ${age} dias; a atualização diária falhou desde então.`
      : "";
  document.getElementById("pm25-scope").textContent =
    `Rodada de ${issued}. Média diária em µg/m³, dia local (UTC−3).${stale}`;
  const body = document.getElementById("pm25-body");
  if (!dates.length) {
    body.innerHTML =
      "<p>Todos os dias desta rodada já passaram. Aguarde a próxima atualização.</p>";
    return;
  }
  const cell = (v) =>
    `<td class="${v > GUIDELINE ? "pm25-above" : ""}">${f1(v)}</td>`;
  body.innerHTML = `<div class="study-headline"><div><strong>${above}</strong><span>regiões com algum dia acima de ${GUIDELINE} µg/m³</span><small>diretriz diária da OMS (2021)</small></div><div><strong>${regions.length ? f1(regions[0].max) : "—"}</strong><span>${regions.length ? escape(regions[0].props.name) : "sem regiões"}</span><small>maior média diária prevista</small></div></div>
    <p><label for="pm25-state">Estado </label><select id="pm25-state"><option value="">Todos</option>${states.map((s) => `<option value="${escape(s)}"${s === state ? " selected" : ""}>${escape(s)}</option>`).join("")}</select></p>
    <div class="study-scroll" tabindex="0" role="region" aria-label="Tabela da previsão de PM2,5 por região"><table class="study-table"><caption class="sr-only">PM2,5 previsto por região de saúde e dia, em µg/m³, da maior para a menor máxima</caption><thead><tr><th scope="col">Região de saúde</th><th scope="col">UF</th>${dates.map((d) => `<th scope="col">${escape(dayLabel(d))}</th>`).join("")}</tr></thead><tbody>${regions.map((r) => `<tr><th scope="row">${escape(r.props.name)} <span class="study-muted">${escape(r.code)}</span></th><td>${escape(r.props.state)}</td>${r.days.map(cell).join("")}</tr>`).join("")}</tbody></table></div>
    <h2>Quão boa é essa previsão</h2>
    <p>Comparada à reanálise CAMS de 2019 a 2025, a previsão do próprio dia fica, na mediana das regiões, 2,7 µg/m³ abaixo no ano todo e 4,5 µg/m³ abaixo de julho a outubro, quando há queimadas. Nesses meses, a correlação com a reanálise cai de 0,55 no próprio dia para 0,41 quatro dias à frente. Use os valores como tendência, não como medida.</p>
    <p class="study-muted">Em destaque, dias acima de ${GUIDELINE} µg/m³. ${forecast.attribution.map(escape).join(" ")} <a href="${import.meta.env.BASE_URL}data/pm25-forecast.json" download>Baixar a previsão (JSON) →</a></p>`;
  const select = document.getElementById("pm25-state");
  // Re-rendering replaces the select, so keyboard focus has to be put back.
  if (focus) select.focus();
  select.addEventListener("change", (event) =>
    renderPm25(forecast, geography, event.target.value, true),
  );
}
