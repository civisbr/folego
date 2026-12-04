import "./style.css";
import { renderStudy, studyPage } from "./study.js";
import { researchPage } from "./research.js";
import { performancePage, renderPerformance } from "./pm25-performance.js";
import { renderAdmissionsHistory } from "./admissions-history.js";
import { renderBacktest, backtestPage } from "./backtest.js";
import { forecastView, dayLabel, f1, GUIDELINE, qualityText } from "./pm25.js";
import * as maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
maplibregl.setWorkerUrl(workerUrl);

const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const normalize = (text) =>
  text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
const escape = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const stateNames = {
  AC: "Acre",
  AL: "Alagoas",
  AP: "Amapá",
  AM: "Amazonas",
  BA: "Bahia",
  CE: "Ceará",
  DF: "Distrito Federal",
  ES: "Espírito Santo",
  GO: "Goiás",
  MA: "Maranhão",
  MT: "Mato Grosso",
  MS: "Mato Grosso do Sul",
  MG: "Minas Gerais",
  PA: "Pará",
  PB: "Paraíba",
  PR: "Paraná",
  PE: "Pernambuco",
  PI: "Piauí",
  RJ: "Rio de Janeiro",
  RN: "Rio Grande do Norte",
  RS: "Rio Grande do Sul",
  RO: "Rondônia",
  RR: "Roraima",
  SC: "Santa Catarina",
  SP: "São Paulo",
  SE: "Sergipe",
  TO: "Tocantins",
};
const svg = (body) =>
  `<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
$("search-icon").innerHTML = svg(
  '<circle cx="20" cy="20" r="13"/><path d="m30 30 11 11"/>',
);
let geography, forecast, municipalities, map;
let selectedCode = "11004";
let view;
let filtered = [];
let aggregates = new Map();
let mapReady = false;
let loadFailed = false;
const regionMap = new Map();
const filters = () => ({
  state: $("state").value,
  day: Number($("day").value),
});
const dataURL = (path) => `${import.meta.env.BASE_URL}data/${path}`;

async function getJSON(path) {
  const response = await fetch(dataURL(path));
  if (!response.ok)
    throw new Error(`É impossível carregar ${path} (${response.status}).`);
  return response.json();
}

function update() {
  if (!forecast || loadFailed) return;
  view = forecastView(forecast, geography, $("state").value);
  const previousDay = $("day").value;
  const nextOptions = view.shown.map((k) => String(k));
  if (
    [...$("day").options].map((option) => option.value).join() !==
    nextOptions.join()
  ) {
    $("day").innerHTML = view.shown
      .map(
        (k) =>
          `<option value="${k}">${escape(dayLabel(forecast.dates[k]))} · dia ${k}</option>`,
      )
      .join("");
  }
  $("day").value = nextOptions.includes(previousDay)
    ? previousDay
    : (nextOptions[0] ?? "");
  const f = filters();
  const available = view.shown.length > 0;
  filtered = geography.features.filter((feature) =>
    view.regions.some((r) => r.code === feature.properties.code),
  );
  aggregates = new Map(view.regions.map((r) => [r.code, r]));
  $("total-above").textContent = available
    ? number.format(view.regions.filter((r) => r.max > GUIDELINE).length)
    : "—";
  $("total-max").textContent =
    available && view.regions.length ? `${f1(view.regions[0].max)} µg/m³` : "—";
  $("max-region").textContent =
    available && view.regions.length
      ? view.regions[0].props.name
      : "Sem previsão disponível";
  $("issued-on").textContent = dayLabel(forecast.issued_on);
  $("pm25-scope").textContent = view.scope;
  $("snapshot-label").textContent = available
    ? `${f.state ? stateNames[f.state] : "Brasil"} · médias diárias em µg/m³ · pesquisa, não validada`
    : "Todos os dias desta rodada já passaram. Aguarde a próxima atualização.";
  $("map-date").textContent = available
    ? dayLabel(forecast.dates[f.day])
    : "Rodada expirada";
  $("day").disabled = !available;
  $("reset").hidden = !f.state && f.day === view.shown[0] && !$("search").value;
  if (!aggregates.has(selectedCode))
    selectedCode = filtered[0]?.properties.code;
  updateDetail();
  updateMap();
  updateTable();
}

function updateDetail() {
  const r = aggregates.get(selectedCode);
  if (!r) return;
  const p = r.props;
  $("region-title").textContent = `${p.name} · ${p.state}`;
  $("region-subtitle").textContent = `Região de saúde ${p.code}`;
  $("region-pm25").textContent = view.shown.length
    ? `${f1(r.pm25[filters().day])} µg/m³`
    : "Sem previsão vigente";
  $("chart-horizon").textContent = "(dias disponíveis da rodada)";
  drawChart(
    view.shown.map((k) => ({ date: forecast.dates[k], value: r.pm25[k] })),
  );
}

function drawChart(days) {
  if (!days.length) {
    $("chart").innerHTML = "<p>Todos os dias desta rodada já passaram.</p>";
    return;
  }
  const w = 420,
    h = 175,
    left = 35,
    right = 12,
    top = 12,
    bottom = 30;
  const max = Math.max(
    20,
    Math.ceil((Math.max(...days.map((d) => d.value)) * 1.12) / 10) * 10,
  );
  const x = (i) =>
    days.length === 1
      ? (w + left - right) / 2
      : left + (i * (w - left - right)) / (days.length - 1);
  const y = (v) => top + (h - top - bottom) * (1 - v / max);
  const line = days
    .map((d, i) => `${i ? "L" : "M"}${x(i)},${y(d.value)}`)
    .join(" ");
  const rows = Array.from({ length: 5 }, (_, i) => {
    const v = (max * i) / 4;
    return `<line x1="${left}" x2="${w - right}" y1="${y(v)}" y2="${y(v)}" stroke="#d7d9cb"/><text x="${left - 8}" y="${y(v) + 4}" text-anchor="end" font-size="10" fill="#5c6255">${number.format(v)}</text>`;
  }).join("");
  $("chart").innerHTML =
    `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="PM2,5 previsto em µg/m³: ${days.map((d) => `${dayLabel(d.date)}: ${f1(d.value)}`).join("; ")}"><title>Previsão diária de PM2,5</title>${rows}<line x1="${left}" x2="${w - right}" y1="${y(GUIDELINE)}" y2="${y(GUIDELINE)}" stroke="#8b4a00" stroke-dasharray="4 4"/><path d="${line}" stroke="#173f28" stroke-width="2" fill="none"/>${days.map((d, i) => `<circle cx="${x(i)}" cy="${y(d.value)}" r="4" fill="#173f28"/><text x="${x(i)}" y="${h - 9}" text-anchor="middle" font-size="11" fill="#414c3a">${escape(dayLabel(d.date).split(", ").pop())}</text>`).join("")}</svg>`;
}

function updateMap() {
  if (!mapReady) return;
  const f = filters(),
    expression = ["match", ["get", "code"]];
  for (const [code, r] of aggregates) {
    const value = view.shown.length ? r.pm25[f.day] : null;
    expression.push(
      code,
      value === null
        ? "#e8e8df"
        : value <= 15
          ? "#a8c78b"
          : value < 35
            ? "#fac34d"
            : value < 60
              ? "#f28a35"
              : "#cf4a1b",
    );
  }
  expression.push("#e8e8df");
  map.setPaintProperty("regions-fill", "fill-color", expression);
  for (const layer of ["regions-fill", "regions-line"])
    map.setFilter(layer, f.state ? ["==", ["get", "state"], f.state] : null);
  map.setFilter("selected-line", ["==", ["get", "code"], selectedCode || ""]);
}

function createMap() {
  const protocol = new Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {},
      layers: [
        {
          id: "background",
          type: "background",
          paint: { "background-color": "#eeeee5" },
        },
      ],
    },
    center: [-53.5, -14],
    zoom: 2.6,
    minZoom: 1.5,
    maxZoom: 10,
    attributionControl: false,
    renderWorldCopies: false,
    dragRotate: false,
    pitchWithRotate: false,
  });
  map.addControl(
    new maplibregl.NavigationControl({ showCompass: false }),
    "top-left",
  );
  map.addControl(
    new maplibregl.AttributionControl({
      compact: true,
      customAttribution: "IBGE · Ministério da Saúde",
    }),
    "bottom-right",
  );
  map.on("load", () => {
    map.addSource("regions", { type: "geojson", data: geography });
    map.addLayer({
      id: "regions-fill",
      type: "fill",
      source: "regions",
      paint: { "fill-color": "#a8c78b", "fill-opacity": 0.94 },
    });
    map.addLayer({
      id: "regions-line",
      type: "line",
      source: "regions",
      paint: { "line-color": "#faf8f4", "line-width": 0.7 },
    });
    map.addLayer({
      id: "selected-line",
      type: "line",
      source: "regions",
      paint: { "line-color": "#173f28", "line-width": 2 },
    });
    for (const [name, coords] of [
      ["Porto Velho", [-63.9, -8.76]],
      ["Manaus", [-60.02, -3.1]],
      ["Belém", [-48.5, -1.45]],
      ["Salvador", [-38.51, -12.97]],
      ["Brasília", [-47.88, -15.79]],
      ["São Paulo", [-46.63, -23.55]],
      ["Rio de Janeiro", [-43.17, -22.91]],
    ]) {
      const marker = document.createElement("span");
      marker.className = "city-marker";
      marker.textContent = name;
      new maplibregl.Marker({ element: marker, anchor: "left" })
        .setLngLat(coords)
        .addTo(map);
    }
    map.fitBounds(
      [
        [-74, -34],
        [-34, 6],
      ],
      { padding: { top: 8, bottom: 16, left: 15, right: 15 }, duration: 0 },
    );
    mapReady = true;
    updateMap();
    map.once("idle", () => {
      $("map").dataset.ready =
        map.queryRenderedFeatures({ layers: ["regions-fill"] }).length > 0
          ? "true"
          : "false";
    });
  });
  map.on("click", "regions-fill", (event) => {
    selectRegion(event.features[0].properties.code);
  });
  map.on("mouseenter", "regions-fill", () => {
    map.getCanvas().style.cursor = "pointer";
  });
  map.on("mouseleave", "regions-fill", () => {
    map.getCanvas().style.cursor = "";
  });
  map.on("error", (event) => {
    console.warn("Mapa:", event.error?.message);
  });
}

function selectRegion(code, fly = false) {
  const feature = regionMap.get(code);
  if (!feature) return;
  selectedCode = code;
  if ($("state").value && $("state").value !== feature.properties.state)
    $("state").value = "";
  update();
  if (fly && mapReady)
    map.flyTo({
      center: feature.properties.center,
      zoom: 5,
      duration: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? 0
        : 650,
    });
}

function updateTable() {
  if (!view || loadFailed || $("region-list").hidden) return;
  $("regions-head").innerHTML =
    `<tr><th scope="col">Região de saúde</th><th scope="col">UF</th>${view.shown.map((k) => `<th scope="col">${escape(dayLabel(forecast.dates[k]))}</th>`).join("")}</tr>`;
  $("regions-body").innerHTML = view.shown.length
    ? view.regions
        .map(
          (r) =>
            `<tr><th scope="row"><button data-region="${r.code}">${escape(r.props.name)} <span class="study-muted">${r.code}</span></button></th><td>${escape(r.props.state)}</td>${view.shown.map((k) => `<td class="${r.pm25[k] > GUIDELINE ? "pm25-above" : ""}">${f1(r.pm25[k])}</td>`).join("")}</tr>`,
        )
        .join("")
    : "";
}

function search() {
  if (!view || loadFailed) return;
  const query = normalize($("search").value.trim());
  $("search-results").hidden = query.length < 2;

  if (query.length < 2) return;
  const f = filters();
  const cities = municipalities
    .filter(
      (city) =>
        (!f.state || city.state === f.state) &&
        normalize(city.municipality).includes(query),
    )
    .slice(0, 6);
  const regions = geography.features
    .filter(
      (feature) =>
        (!f.state || feature.properties.state === f.state) &&
        normalize(feature.properties.name).includes(query),
    )
    .slice(0, 4);
  $("search-results").innerHTML =
    [
      ...cities.map(
        (city) =>
          `<button data-region="${city.health_region_code}">${escape(city.municipality)} · ${city.state}<small>Município · ${escape(regionMap.get(city.health_region_code)?.properties.name || "")}</small></button>`,
      ),
      ...regions.map(
        (feature) =>
          `<button data-region="${feature.properties.code}">${escape(feature.properties.name)} · ${feature.properties.state}<small>Região de saúde</small></button>`,
      ),
    ].join("") ||
    "<p>Nenhum resultado. Tente outro município ou limpe o filtro de estado.</p>";
}

function openDetails() {
  const p = regionMap.get(selectedCode)?.properties,
    a = aggregates.get(selectedCode);
  if (!p || !a) return;
  const cities = municipalities.filter(
    (city) => city.health_region_code === selectedCode,
  );
  $("dialog-title").textContent = `${p.name} · ${p.state}`;
  $("dialog-content").innerHTML =
    `<p>Região de saúde <b>${escape(p.code)}</b> · ${cities.length} municípios na correspondência territorial.</p><p>Previsão de PM2,5 do Copernicus/CAMS, ponderada pela população. Pesquisa, não validada; não é previsão de internações.</p><h3>Municípios desta região</h3><p>${cities.map((city) => escape(city.municipality)).join(" · ")}</p><p><a href="#dados" id="dialog-data">Acessar arquivos abertos</a></p>`;
  $("region-dialog").showModal();
  $("dialog-data").addEventListener("click", () => $("region-dialog").close());
}

const repo = "https://github.com/civisbr/folego/blob/main/docs/";
const pages = {
  estudo: studyPage,
  pesquisas: researchPage,
  "desempenho-pm25": performancePage,
  avaliacao: backtestPage,
  "como-funciona": () =>
    `<div class="eyebrow">METODOLOGIA E LIMITAÇÕES</div><h1>Exposição e associação com a saúde.</h1><h2>Previsão de PM2,5</h2><p>O painel mostra o PM2,5 total previsto pelo Copernicus/CAMS, ponderado pela população WorldPop 2020 em cada região de saúde. Cada média diária segue o dia local UTC−3; Fernando de Noronha é encaixado na célula mais próxima da grade. Dias passados são ocultados e rodadas antigas recebem aviso.</p><h2>Estudo de associação</h2><p>Modelos quasi-Poisson por região relacionam o PM2,5 às internações do SIH/SUS, com defasagens de 0 a 7 dias e ajuste por meteorologia, sazonalidade e outros confundidores. Uma meta-análise de efeitos aleatórios combina as estimativas de 413 regiões.</p><h2>Por que não prevemos internações</h2><p>Nos backtests nacionais de 2019 a 2025, acrescentar o PM2,5 observado ou previsto não melhorou a previsão de internações. A razão de MAE com/sem PM2,5 ficou entre 1,001 e 1,007, com detecção semelhante dos picos. Associação não garante capacidade de prever. Por isso o site publica exposição e associação, sem previsão de internações ou pagamentos. <a href="#avaliacao">Confira os erros históricos e os limites da previsão de internações.</a></p><h2>Limitações</h2><ul><li>PM2,5 total não é só fumaça de queimadas.</li><li>Dados ecológicos descrevem associações populacionais e não certificam causalidade individual.</li><li>A previsão subestima a época de queimadas; os valores indicam tendências, não medições locais.</li><li>O SIH cobre internações financiadas pelo SUS, sem toda a saúde suplementar, e está sujeito a erros de registro.</li></ul><p>Consulte a <a href="${repo}methodology.md">metodologia</a> e os <a href="${repo}validation.md">resultados e critérios de validação</a>.</p>`,
  dados: () =>
    `<div class="eyebrow">DADOS ABERTOS · CC BY 4.0</div><h1>Transparência para respirar melhor.</h1><p>Arquivos reais, estáticos e acessíveis sem cadastro. Previsão ambiental e estudo são resultados de pesquisa, sem validação operacional.</p><div class="data-cards">${[
      [
        "Previsão de PM2,5",
        "Médias diárias do Copernicus/CAMS ponderadas pela população, em µg/m³.",
        "pm25-forecast.json",
      ],
      [
        "Estudo de associação",
        "Riscos relativos combinados, sem contagens de pacientes nem efeitos por região.",
        "study.json",
      ],
      [
        "Regiões de saúde",
        "Polígonos do IBGE agregados pela correspondência do Ministério da Saúde.",
        "regions.geojson",
      ],
      [
        "Correspondência territorial",
        "Municípios e respectivas regiões de saúde. Disponível também em CSV.",
        "municipalities.json",
      ],
      [
        "Avaliação de internações",
        "Erros históricos dos totais de cinco dias, cobertura e detecção de picos; não contém previsões atuais.",
        "backtest.json",
      ],
      [
        "Série nacional de internações de 2025",
        "Totais observados e estimados de cinco dias para cada data de emissão retrospectiva.",
        "admissions-history.json",
      ],
    ]
      .map(
        ([title, description, file]) =>
          `<article class="data-card"><h2>${title}</h2><p>${description}</p><a href="${dataURL(file)}" download>Baixar ${file.endsWith("geojson") ? "GeoJSON" : "JSON"}</a>${file === "municipalities.json" ? ` · <a href="${dataURL("municipalities.csv")}" download>CSV</a>` : ""}</article>`,
      )
      .join(
        "",
      )}</div><h2>API pública estática</h2><p>Os mesmos arquivos alimentam o painel, sem autenticação nem backend:</p><p>${["pm25-forecast.json", "study.json", "backtest.json", "admissions-history.json", "regions.geojson", "municipalities.json", "manifest.json", "schema.json"].map((file) => `<code>GET ./data/${file}</code>`).join("<br>")}</p><p>Na previsão, selecione a região por <code>code</code>; cada posição de <code>pm25</code> corresponde à mesma posição de <code>dates</code>. O <a href="${dataURL("schema.json")}">esquema</a> documenta previsão, estudo e avaliação histórica.</p><h2>Privacidade</h2><p>Microdados e identificadores de AIH ficam fora do site. O estudo publica apenas estimativas combinadas. Novas agregações de saúde exigem revisão de risco e supressão de contagens menores que 5.</p><h2>Fontes e licenças</h2><p>DATASUS/Ministério da Saúde, Copernicus/CAMS, WorldPop e IBGE. Código MIT; dados derivados CC BY 4.0, preservadas as condições das fontes. <a href="${dataURL("manifest.json")}">Manifesto de proveniência</a>.</p>`,
  sobre: () =>
    `<div class="eyebrow">UMA INICIATIVA CIVISBR</div><h1>Mais antecedência.<br>Mais fôlego para o SUS.</h1><p>O Fôlego é um observatório aberto de exposição à poluição e sua associação com a saúde.</p><h2>Uma pergunta testada</h2><p>Quanto a fumaça custará ao SUS nos próximos dias, em internações e valores pagos? Testamos essa pergunta com dados nacionais. Com este modelo e estes dados, o PM2,5 não acrescentou capacidade de prever internações. Não publicamos essas previsões.</p><p>O site oferece a previsão de exposição do Copernicus/CAMS por região de saúde e o estudo de associação com internações do SUS. Métodos, resultados e limitações são abertos.</p><div class="content-callout"><b>Não é ferramenta clínica.</b><p>O Fôlego não faz diagnóstico individual e não substitui a vigilância epidemiológica oficial. Os resultados são de pesquisa, sem validação operacional.</p></div><h2>Construção pública</h2><p><a href="https://github.com/civisbr/folego">Conheça o projeto no GitHub</a>. Para revisar a metodologia, corrigir dados ou melhorar a acessibilidade, <a href="https://github.com/civisbr/folego/issues">abra uma issue</a>.</p>`,
};

function route() {
  let key = location.hash.slice(1) || "painel";
  if (key === "pm25") {
    history.replaceState(null, "", "#painel");
    key = "painel";
  }
  const isPanel = !pages[key];
  $("dashboard").hidden = !isPanel;
  $("content-page").hidden = isPanel;
  document.querySelectorAll("nav a").forEach((a) => {
    if (a.hash === `#${isPanel ? "painel" : key}`)
      a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  const titles = {
    dados: "Dados abertos",
    sobre: "Sobre",
    estudo: "Estudo PM2,5",
    pesquisas: "Estudos e notebooks",
    "desempenho-pm25": "Desempenho da previsão de PM2,5",
    avaliacao: "Avaliação de internações",
    "como-funciona": "Como funciona",
  };
  document.title = `${isPanel ? "Painel" : titles[key]} · Fôlego`;
  if (!isPanel) {
    $("content-page").innerHTML = pages[key]();
    if (key === "estudo") loadStudy();
    if (key === "desempenho-pm25") loadPerformance();
    if (key === "avaliacao") loadBacktest();
  } else if (map) requestAnimationFrame(() => map.resize());
  if (loadFailed) $("error").hidden = false;
}

let performance;
async function loadPerformance() {
  const section = $("pm25-performance");
  try {
    const candidate = performance ?? (await getJSON("pm25-performance.json"));
    if (section === $("pm25-performance")) {
      renderPerformance(section, candidate);
      performance = candidate;
    }
  } catch {
    if (section === $("pm25-performance"))
      section.textContent = "Não foi possível carregar a comparação histórica.";
  }
}

let study;
async function loadStudy() {
  try {
    study ??= await getJSON("study.json");
    if (study.mode !== "research" || study.validated !== false)
      throw new Error(
        "Os resultados do estudo precisam vir marcados como pesquisa.",
      );
    if (location.hash === "#estudo") renderStudy(study);
  } catch (error) {
    const scope = $("study-scope");
    if (scope)
      scope.textContent = `Não foi possível carregar os resultados do estudo. ${error.message}`;
  }
}

let admissionsHistory;
async function loadAdmissionsHistory() {
  const section = $("admissions-history");
  try {
    const candidate =
      admissionsHistory ?? (await getJSON("admissions-history.json"));
    if (section === $("admissions-history")) {
      renderAdmissionsHistory(section, candidate);
      admissionsHistory = candidate;
    }
  } catch {
    if (section === $("admissions-history"))
      section.textContent =
        "Não foi possível carregar a série histórica nacional de 2025.";
  }
}

let backtest;
async function loadBacktest() {
  void loadAdmissionsHistory();
  const scope = $("backtest-scope");
  try {
    const candidate = backtest ?? (await getJSON("backtest.json"));
    if (scope === $("backtest-scope")) {
      renderBacktest(candidate);
      backtest = candidate;
    }
  } catch (error) {
    if (scope === $("backtest-scope"))
      scope.textContent = `Não foi possível carregar a avaliação histórica. ${error.message}`;
  }
}

$("state").addEventListener("change", () => {
  update();
  if (mapReady) {
    const f = filters();
    if (f.state) {
      const city = filtered[0];
      if (city)
        map.flyTo({ center: city.properties.center, zoom: 4, duration: 0 });
    } else
      map.fitBounds(
        [
          [-74, -34],
          [-34, 6],
        ],
        { padding: 20, duration: 0 },
      );
  }
});
$("day").addEventListener("change", update);
$("search").addEventListener("input", search);
$("search").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    $("search-results").hidden = true;
  }
  if (event.key === "ArrowDown") {
    event.preventDefault();
    $("search-results").querySelector("button")?.focus();
  }
});
$("search-results").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    $("search-results").hidden = true;
    $("search").focus();
  }
});
$("search-results").addEventListener("click", (event) => {
  const button = event.target.closest("[data-region]");
  if (!button) return;
  selectRegion(button.dataset.region, true);
  $("search").value = button.firstChild.textContent;
  $("search-results").hidden = true;
  $("reset").hidden = false;
  $("search").focus();
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".search-field")) {
    $("search-results").hidden = true;
  }
});
$("reset").addEventListener("click", () => {
  $("state").value = "";
  $("day").value = String(view.shown[0] ?? "");
  $("search").value = "";
  selectedCode = "11004";
  update();
  if (mapReady)
    map.fitBounds(
      [
        [-74, -34],
        [-34, 6],
      ],
      { padding: 20, duration: 0 },
    );
});
$("show-table").addEventListener("click", () => {
  $("region-list").hidden = false;
  updateTable();
  $("list-title").focus({ preventScroll: true });
  $("region-list").scrollIntoView({ block: "start" });
});
$("hide-table").addEventListener("click", () => {
  $("region-list").hidden = true;
  $("show-table").focus();
});
$("regions-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-region]");
  if (button) {
    selectRegion(button.dataset.region, true);
    $("region-title").focus({ preventScroll: true });
    $("region-title").scrollIntoView({ block: "center" });
  }
});
$("region-details").addEventListener("click", openDetails);
$("close-dialog").addEventListener("click", () => $("region-dialog").close());
$("region-dialog").addEventListener("click", (event) => {
  if (event.target === $("region-dialog")) {
    const rect = event.target.getBoundingClientRect();
    if (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    )
      event.target.close();
  }
});
window.addEventListener("hashchange", () => {
  route();
  window.scrollTo(0, 0);
});
route();

try {
  [geography, forecast, municipalities] = await Promise.all([
    getJSON("regions.geojson"),
    getJSON("pm25-forecast.json"),
    getJSON("municipalities.json"),
  ]);
  view = forecastView(forecast, geography);
  $("quality-text").textContent = qualityText;
  $("forecast-attribution").textContent = forecast.attribution.join(" ");
  for (const feature of geography.features)
    regionMap.set(feature.properties.code, feature);
  for (const [code, name] of Object.entries(stateNames).sort((a, b) =>
    a[1].localeCompare(b[1], "pt-BR"),
  )) {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = `${name} · ${code}`;
    $("state").append(option);
  }
  update();
  for (const id of ["search", "state", "day", "show-table", "region-details"])
    $(id).disabled = id === "day" && !view.shown.length;
  let lastLocalDay = new Date(Date.now() - 3 * 3600000)
    .toISOString()
    .slice(0, 10);
  const refreshDay = () => {
    const localDay = new Date(Date.now() - 3 * 3600000)
      .toISOString()
      .slice(0, 10);
    if (localDay !== lastLocalDay) {
      lastLocalDay = localDay;
      update();
    }
  };
  setInterval(refreshDay, 60000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshDay();
  });
  try {
    createMap();
  } catch (error) {
    $("map").innerHTML =
      '<p style="padding:24px">O mapa exige WebGL. Use “Ver lista de regiões” abaixo para explorar todos os dados.</p>';
    console.warn(error.message);
  }
} catch (error) {
  loadFailed = true;
  $("error").hidden = false;
  $("error").textContent =
    `Não foi possível carregar os dados do painel. Recarregue a página ou tente novamente mais tarde. ${error.message}`;
  $("snapshot-label").textContent = "Dados indisponíveis";
}
