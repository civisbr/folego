export const GUIDELINE = 15;
export const f1 = (value) => value.toFixed(1).replace(".", ",");
export const dayLabel = (iso) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("pt-BR", {
    timeZone: "UTC",
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  });
export const qualityText =
  "Comparada à reanálise CAMS de 2019 a 2025, a previsão do próprio dia fica, na mediana das regiões, 2,7 µg/m³ abaixo no ano todo e 4,5 µg/m³ abaixo de julho a outubro, quando há queimadas. Nesses meses, a correlação com a reanálise cai de 0,55 no próprio dia para 0,41 quatro dias à frente. Use os valores como tendência, não como medida.";

function validDate(value) {
  return (
    typeof value === "string" &&
    /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(`${value}T00:00:00Z`)) &&
    new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value
  );
}

export function forecastView(forecast, geography, state = "") {
  if (forecast.mode !== "research" || forecast.validated !== false)
    throw new Error("A previsão precisa vir marcada como pesquisa.");
  if (
    !validDate(forecast.issued_on) ||
    !Array.isArray(forecast.dates) ||
    forecast.dates.length !== 5 ||
    !forecast.dates.every(
      (date, k) =>
        validDate(date) &&
        Date.parse(date) === Date.parse(forecast.issued_on) + k * 86400000,
    )
  )
    throw new Error("Datas da previsão inválidas.");
  if (
    !Array.isArray(forecast.attribution) ||
    !forecast.attribution.length ||
    !forecast.attribution.every((value) => typeof value === "string")
  )
    throw new Error("Atribuição da previsão inválida.");
  const names = new Map(
    geography.features.map((f) => [f.properties.code, f.properties]),
  );
  const codes = new Set();
  if (!Array.isArray(forecast.regions) || !forecast.regions.length)
    throw new Error("Previsão sem regiões.");
  for (const region of forecast.regions) {
    if (
      !names.has(region.code) ||
      codes.has(region.code) ||
      !Array.isArray(region.pm25) ||
      region.pm25.length !== 5 ||
      !region.pm25.every(
        (value) => Number.isFinite(value) && value >= 0 && value <= 1000,
      )
    )
      throw new Error("Região com previsão inválida.");
    codes.add(region.code);
  }
  if (codes.size !== names.size)
    throw new Error("Cobertura regional incompleta.");
  // Forecast days and freshness both follow the published local day (UTC−3).
  const today = new Date(Date.now() - 3 * 3600000).toISOString().slice(0, 10);
  const age = Math.round(
    (Date.parse(today) - Date.parse(forecast.issued_on)) / 86400000,
  );
  if (age < 0) throw new Error("Rodada com data futura.");
  const shown = forecast.dates
    .map((date, k) => (date >= today ? k : -1))
    .filter((k) => k >= 0);
  const regions = forecast.regions
    .map((region) => ({
      ...region,
      props: names.get(region.code),
      max: shown.length ? Math.max(...shown.map((k) => region.pm25[k])) : null,
    }))
    .filter((region) => !state || region.props.state === state)
    .sort((a, b) => b.max - a.max || a.code.localeCompare(b.code));
  const issued = new Date(`${forecast.issued_on}T12:00:00Z`).toLocaleDateString(
    "pt-BR",
    { timeZone: "UTC" },
  );
  const stale =
    age > 1
      ? ` Atenção: esta rodada tem ${age} dias; a atualização diária falhou desde então.`
      : "";
  return {
    shown,
    regions,
    scope: `Rodada de ${issued}, 00 UTC. Média diária em µg/m³, dia local (UTC−3).${stale}`,
  };
}
