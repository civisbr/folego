const OUTCOMES = {
  respiratory: "Respiratórias",
  pneumonia: "Pneumonia",
  asthma: "Asma",
  circulatory: "Circulatórias",
  negative_control: "Lesões (controle negativo)",
};
const f1 = (value) => value.toFixed(1).replace(".", ",");
const percent = (value) => (value === null ? "—" : `${f1(value)}%`);
const fraction = (value) => (value === null ? "—" : percent(value * 100));
const integer = (value) => value.toLocaleString("pt-BR");
const escape = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const score = (value, max = Infinity) =>
  value === null ||
  (typeof value === "number" &&
    Number.isFinite(value) &&
    value >= 0 &&
    value <= max);
const count = (value) => Number.isInteger(value) && value >= 0;
const matches = (actual, expected) =>
  JSON.stringify(actual) === JSON.stringify(expected);

export const backtestPage = () =>
  `<div class="eyebrow">Avaliação histórica · sem validação operacional</div><h1>Até onde conseguimos prever internações?</h1><p>Testamos previsões de totais de internações do SUS em períodos passados. Aqui você vê quanto os modelos erraram e o que ainda falta para uma previsão pública atual.</p><section id="admissions-history" aria-label="Série histórica de internações"><p role="status">Carregando série nacional de 2025…</p></section><p id="backtest-scope" role="status">Carregando avaliação…</p><div id="backtest-body"></div>`;

function validate(report) {
  if (
    report.kind !== "admissions_backtest" ||
    report.schema_version !== "1.0" ||
    report.mode !== "research" ||
    report.validated !== false
  )
    throw new Error(
      "Os dados precisam estar identificados como avaliação histórica sem validação operacional.",
    );
  const evaluation = report.evaluation;
  if (
    !evaluation ||
    !matches(evaluation.years, [2019, 2020, 2021, 2022, 2023, 2024, 2025]) ||
    !matches(evaluation.months, [7, 8, 9, 10]) ||
    !matches(evaluation.lead_days, [0, 1, 2, 3, 4]) ||
    evaluation.total_days !== 5 ||
    evaluation.training_delay_days !== 62 ||
    evaluation.age_group !== "all" ||
    evaluation.unit !== "admission_counts" ||
    evaluation.aggregation !== "median_across_region_year_folds"
  )
    throw new Error("Desenho da avaliação incompatível com esta página.");
  if (
    !count(report.regions) ||
    report.regions === 0 ||
    !/^\d{4}-\d{2}-\d{2}T/.test(report.generated_at) ||
    !Number.isFinite(Date.parse(report.generated_at)) ||
    !/^[a-f0-9]{64}$/.test(report.source?.sha256) ||
    !/^[a-f0-9]{7,40}$/.test(report.source?.git_commit)
  )
    throw new Error("Proveniência da avaliação inválida.");
  if (
    !Array.isArray(report.results) ||
    report.results.length !== Object.keys(OUTCOMES).length ||
    new Set(report.results.map((row) => row.outcome)).size !==
      report.results.length
  )
    throw new Error("Desfechos ausentes ou duplicados na avaliação.");
  for (const row of report.results) {
    if (
      !Object.hasOwn(OUTCOMES, row.outcome) ||
      ![
        "regions",
        "folds",
        "issue_days",
        "fold_errors",
        "stratum_errors",
        "observed_peaks",
      ].every((key) => count(row[key])) ||
      row.regions === 0 ||
      row.regions > report.regions ||
      row.folds === 0 ||
      !score(row.median_mape_forecast) ||
      !score(row.median_mape_baseline) ||
      !score(row.median_mae_ratio_forecast_baseline) ||
      !score(row.share_folds_forecast_better_than_baseline, 1)
    )
      throw new Error("Métricas ou denominadores inválidos na avaliação.");
    for (const variant of ["forecast", "baseline"]) {
      const peaks = row[`peaks_${variant}`];
      if (
        !peaks ||
        !score(peaks.precision, 1) ||
        !score(peaks.recall, 1) ||
        !count(peaks.hits) ||
        peaks.hits > row.observed_peaks
      )
        throw new Error("Métricas de picos inválidas na avaliação.");
    }
  }
}

function chart(rows) {
  const width = 850,
    left = 235,
    right = 70,
    top = 35,
    step = 74;
  const max = Math.max(
    20,
    Math.ceil(
      Math.max(
        ...rows.flatMap((row) => [
          row.median_mape_forecast ?? 0,
          row.median_mape_baseline ?? 0,
        ]),
      ) / 20,
    ) * 20,
  );
  const scale = (value) => (value * (width - left - right)) / max;
  const height = top + rows.length * step + 35;
  const ticks = Array.from({ length: 5 }, (_, i) => (max * i) / 4)
    .map(
      (value) =>
        `<line x1="${left + scale(value)}" x2="${left + scale(value)}" y1="${top - 15}" y2="${height - 35}" class="study-grid"/><text x="${left + scale(value)}" y="${height - 10}" text-anchor="middle">${f1(value)}%</text>`,
    )
    .join("");
  return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Comparação do erro percentual histórico com e sem PM2,5. Valores completos na tabela a seguir."><title>MAPE dos totais de cinco dias: menor é melhor</title>${ticks}${rows
    .map((row, i) => {
      const y = top + i * step;
      return `<text x="${left - 12}" y="${y + 22}" text-anchor="end">${OUTCOMES[row.outcome]}</text>${[
        [row.median_mape_baseline, "baseline", 0],
        [row.median_mape_forecast, "forecast", 25],
      ]
        .map(
          ([value, kind, offset]) =>
            `<rect x="${left}" y="${y + offset}" width="${scale(value ?? 0)}" height="18" class="backtest-${kind}"/><text x="${left + scale(value ?? 0) + 8}" y="${y + offset + 14}">${percent(value)}</text>`,
        )
        .join("")}`;
    })
    .join("")}</svg>`;
}

export function renderBacktest(report) {
  validate(report);
  const rows = Object.keys(OUTCOMES).map((outcome) =>
    report.results.find((row) => row.outcome === outcome),
  );
  const generated = new Date(report.generated_at).toLocaleDateString("pt-BR", {
    timeZone: "UTC",
  });
  const scope = document.getElementById("backtest-scope");
  scope.textContent = `${integer(report.regions)} regiões no conjunto de estudos · todas as idades · julho a outubro de 2019 a 2025 · totais de cinco dias · relatório de ${generated}.`;
  const ratios = rows
    .map((row) => row.median_mae_ratio_forecast_baseline)
    .filter((value) => value !== null);
  const conclusion = !ratios.length
    ? "As razões de MAE estão indisponíveis; não é possível comparar o erro absoluto dos modelos neste resumo."
    : ratios.some((value) => value < 1)
      ? "Há desfechos com menor erro ao acrescentar PM2,5 na comparação mediana de MAE; isso ainda precisa de validação operacional."
      : "Nenhum desfecho com razão de MAE disponível apresentou valor abaixo de 1; não houve ganho nessa comparação mediana ao acrescentar PM2,5.";
  const sourceLink = /^docs\/evidence\/[a-zA-Z0-9_-]+\.json$/.test(
    report.source.path,
  )
    ? `<a href="https://github.com/civisbr/folego/blob/main/${report.source.path}">Relatório de origem</a> · `
    : "";
  document.getElementById("backtest-body").innerHTML = `
    <div class="content-callout"><b>O que estes resultados permitem dizer</b><p>${conclusion} Isso não prova que toda previsão de internações seja impossível. Os números abaixo medem o desempenho destes modelos neste teste histórico.</p></div>
    <h2>Quanto os modelos erraram</h2>
    <p>Comparamos o mesmo desenho de modelo com a previsão arquivada de PM2,5 do CAMS e sem PM2,5. O modelo sem PM2,5 mantém tendência, sazonalidade e os demais ajustes; não é uma comparação com uma média simples.</p>
    <div class="backtest-legend"><span><i class="backtest-baseline"></i>Sem PM2,5</span><span><i class="backtest-forecast"></i>Com previsão CAMS</span></div>
    <div class="study-scroll backtest-chart" tabindex="0" role="region" aria-label="Gráfico dos erros históricos">${chart(rows)}</div>
    <div class="study-scroll" tabindex="0" role="region" aria-label="Tabela dos erros históricos"><table class="study-table"><caption>Erro dos totais de cinco dias — menor é melhor</caption><thead><tr><th scope="col">Internações</th><th scope="col">MAPE sem PM2,5</th><th scope="col">MAPE com CAMS</th><th scope="col">Razão de MAE com/sem</th><th scope="col">Regiões avaliadas</th></tr></thead><tbody>${rows.map((row) => `<tr><th scope="row">${OUTCOMES[row.outcome]}</th><td>${percent(row.median_mape_baseline)}</td><td>${percent(row.median_mape_forecast)}</td><td>${row.median_mae_ratio_forecast_baseline === null ? "—" : row.median_mae_ratio_forecast_baseline.toFixed(3).replace(".", ",")}</td><td>${integer(row.regions)}</td></tr>`).join("")}</tbody></table></div>
    <h2>Como ler o erro</h2>
    <p>MAPE é a média do erro absoluto dividido pelo total observado, em porcentagem. Primeiro é calculado para as emissões de cada região e ano; aqui mostramos a mediana dessas avaliações. Totais observados iguais a zero ficam fora do MAPE. O resumo disponível não informa quantos zeros foram excluídos.</p>
    <p><b>Um MAPE de 34,6% não significa 65,4% de precisão nem um intervalo de ±34,6%.</b> Não é uma margem garantida para uma região ou uma próxima previsão. Pode superar 100% e fica instável com poucos eventos.</p>
    <p>MAE mede o erro absoluto em número de internações. Sua razão compara o modelo com CAMS ao modelo sem PM2,5: abaixo de 1 indica menor erro com CAMS; acima de 1, maior erro. Calculamos a mediana das razões por região e ano, e não a razão entre os MAPEs da tabela. O resumo não traz MAE absoluto agregado.</p>
    <h2>E os picos?</h2>
    <p>Um pico é um total de cinco dias acima do percentil 90 do treino. Sensibilidade é a fração de picos observados detectados; valor preditivo positivo é a fração das sinalizações que acertaram um pico. Maior é melhor em ambas as medidas.</p>
    <div class="study-scroll" tabindex="0" role="region" aria-label="Tabela da detecção de picos"><table class="study-table"><caption>Picos: sem PM2,5 e com previsão CAMS</caption><thead><tr><th scope="col">Internações</th><th scope="col">Sensibilidade sem PM2,5</th><th scope="col">Sensibilidade com CAMS</th><th scope="col">Valor preditivo positivo sem PM2,5</th><th scope="col">Valor preditivo positivo com CAMS</th></tr></thead><tbody>${rows.map((row) => `<tr><th scope="row">${OUTCOMES[row.outcome]}</th><td>${fraction(row.peaks_baseline.recall)}</td><td>${fraction(row.peaks_forecast.recall)}</td><td>${fraction(row.peaks_baseline.precision)}</td><td>${fraction(row.peaks_forecast.precision)}</td></tr>`).join("")}</tbody></table></div>
    <p>As métricas de picos somam acertos e denominadores entre avaliações. Janelas consecutivas compartilham quatro dias: um mesmo episódio pode contar várias vezes. Não são episódios independentes.</p>
    <details class="backtest-coverage"><summary>Cobertura e avaliações excluídas</summary><p>Uma avaliação corresponde a uma região e um ano, por desfecho. A quantidade de emissões soma pares região–dia. Asma tem cobertura menor; falhas de ajuste não são convertidas em erro zero.</p><div class="study-scroll" tabindex="0" role="region" aria-label="Denominadores da avaliação"><table class="study-table"><caption>Cobertura do backtest por desfecho</caption><thead><tr><th scope="col">Internações</th><th scope="col">Avaliações válidas</th><th scope="col">Emissões avaliadas</th><th scope="col">Avaliações com falha</th><th scope="col">Estratos com falha</th><th scope="col">Janelas com pico observado</th></tr></thead><tbody>${rows.map((row) => `<tr><th scope="row">${OUTCOMES[row.outcome]}</th><td>${integer(row.folds)}</td><td>${integer(row.issue_days)}</td><td>${integer(row.fold_errors)}</td><td>${integer(row.stratum_errors)}</td><td>${integer(row.observed_peaks)}</td></tr>`).join("")}</tbody></table></div></details>
    <h2>Por que ainda não há previsão atual de internações</h2>
    <ul><li>Os testes usam previsão arquivada de PM2,5, mas meteorologia e SRAG observadas; a exposição anterior à emissão vem de reanálise disponível só meses depois. Isso torna a avaliação otimista.</li><li>O treino termina 62 dias antes de 1º de julho. A maturação medida do SIH exige conferir a disponibilidade real: 98,6% dos registros chegam em três meses e 99,99% em seis meses.</li><li>Os testes cobrem julho a outubro e todas as idades, sem garantia de desempenho no restante do ano, em cada idade ou nas regiões excluídas do estudo de associação.</li><li>Esse estudo com CAMS compara duas variantes da mesma regressão. O experimento de 2025 acima usa outro desenho, com referência sazonal e intervalos avaliados.</li></ul>
    <h2>Contagem ou taxa de internações?</h2><p>Estes testes avaliam contagens de internações, não taxas por 100 mil habitantes. Para publicar taxas, precisamos de denominadores populacionais compatíveis com cada região e ano. Nenhum resultado aqui é risco individual, efeito atribuível à fumaça ou recomendação clínica.</p>
    <h2>Dados para conferir</h2><p>O arquivo público contém somente métricas históricas agregadas e proveniência. A série nacional exibida acima vem do experimento de 2025 com o modelo de árvores.</p><p><a href="${import.meta.env.BASE_URL}data/backtest.json" download>Baixar avaliação histórica (JSON)</a> · ${sourceLink}<a href="https://github.com/civisbr/folego/blob/main/docs/validation.md">Critérios de validação</a></p><p class="study-muted">SHA-256 da evidência: <code>${escape(report.source.sha256)}</code>. Código da análise: <code>${escape(report.source.git_commit)}</code>.</p>`;
}
