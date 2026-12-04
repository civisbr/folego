const CAMS_URL = "https://raw.githubusercontent.com/civisbr/folego/main/web/public/data/pm25-forecast.json";
const IAT_QUERY = new URL("https://geopr.iat.pr.gov.br/server/rest/services/Hosted/boletim_ultimas_24h/FeatureServer/0/query");
const IAT_FIELDS = ["estacao", "hora", "poluente", "conc", "mp2_5_iqa", "chave_conc"];
IAT_QUERY.search = new URLSearchParams({
  where: "estacao='CIC'",
  outFields: IAT_FIELDS.join(","),
  orderByFields: "hora DESC",
  resultRecordCount: "100",
  returnGeometry: "false",
  f: "json",
}).toString();

const CAPTURE_CRON = "17 */2 * * *";
const ISSUE_CRON = "30 19 * * *";
const HOUR = 3600000;
const MAX_BYTES = 256 * 1024;
const REGION = "41002";
const LOCAL_DAY = "UTC-3; mean of the eight 3-hourly forecast steps of each local day";

const iso = (value) => new Date(value).toISOString();
// The upstream CAMS product explicitly defines its daily bins in UTC-3.
const localDay = (value) => iso(value - 3 * HOUR).slice(0, 10);

export function forecastForDay(payload, {day, target, receivedAt}) {
  if (payload?.schema_version !== "1.0" || payload.mode !== "research" ||
      payload.validated !== false || payload.unit !== "µg/m³" ||
      payload.local_day !== LOCAL_DAY || !Array.isArray(payload.regions)) {
    return {status: "unexpected_schema"};
  }
  if (payload.issued_on !== day) {
    return {status: "stale_run", issued_on: payload.issued_on ?? null};
  }
  if (payload.dates?.[0] !== day || payload.dates?.[1] !== target) {
    return {status: "invalid_d1"};
  }
  const generated = Date.parse(payload.generated_at);
  if (!Number.isFinite(generated) || generated > receivedAt ||
      generated < Date.parse(day + "T00:00:00Z")) {
    return {status: "invalid_generation_time"};
  }
  const regions = payload.regions.filter(region => region?.code === REGION);
  const concentration = regions[0]?.pm25?.[1];
  if (regions.length !== 1 || !Number.isFinite(concentration) ||
      concentration < 0 || concentration > 1000) {
    return {status: "invalid_regional_value"};
  }
  return {
    status: "available",
    issued_on: day,
    generated_at: iso(generated),
    pm25_ug_m3: concentration,
    spatial_weighting: payload.weighting ?? null,
    upstream_sha256: payload.source?.sha256 ?? null,
  };
}

function readBulletin(payload, {receivedAt}) {
  if (payload?.error || !Array.isArray(payload?.features) || payload.exceededTransferLimit) {
    return {status: "unexpected_schema", rows: []};
  }
  const rows = payload.features.map(feature => feature?.attributes).filter(row =>
    row?.estacao === "CIC" && Number.isSafeInteger(row.hora) &&
    row.hora > 0 && row.hora <= receivedAt
  ).map(row => Object.fromEntries(IAT_FIELDS.map(field => [field, row[field] ?? null])));
  return {status: rows.length ? "available" : "empty", rows};
}

async function capture(url, read, options) {
  try {
    const response = await options.fetchJson(url);
    if (!response.ok) {
      await response.body?.cancel();
      return {status: "http_error", http_status: response.status};
    }
    const reader = response.body.getReader();
    const bytes = new Uint8Array(MAX_BYTES);
    let size = 0;
    try {
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        if (size + value.length > bytes.length) {
          await reader.cancel();
          return {status: "payload_too_large"};
        }
        bytes.set(value, size);
        size += value.length;
      }
    } finally {
      reader.releaseLock();
    }
    const receivedAt = options.now();
    const content = bytes.subarray(0, size);
    const hash = await crypto.subtle.digest("SHA-256", content);
    return {
      received_at: iso(receivedAt),
      payload_sha256: Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join(""),
      ...read(JSON.parse(new TextDecoder().decode(content)), {receivedAt}),
    };
  } catch (error) {
    return {status: error instanceof SyntaxError ? "invalid_json" : "source_error"};
  }
}

async function archiveRecord(archive, key, record) {
  const stored = await archive.put(key, JSON.stringify(record), {
    onlyIf: new Headers({"If-None-Match": "*"}),
    httpMetadata: {contentType: "application/json"},
  });
  console.log(JSON.stringify({key, status: record.status, written: stored !== null}));
}

export async function runPilot(event, options) {
  if (event.cron !== CAPTURE_CRON && event.cron !== ISSUE_CRON) {
    throw new Error("Unrecognized pilot schedule");
  }
  const scheduled = event.scheduledTime;
  const started = options.now();
  const base = {schema_version: 1, station: "CIC", scheduled_at: iso(scheduled), started_at: iso(started)};
  const readObservations = async () => {
    const result = await capture(IAT_QUERY.href, readBulletin, options);
    return {
      source: IAT_QUERY.href,
      rows: [],
      ...result,
    };
  };
  if (event.cron === CAPTURE_CRON) {
    const observations = await readObservations();
    await archiveRecord(options.archive, "v1/iat/" + base.scheduled_at + ".json",
      {...base, status: observations.status, observations});
    return;
  }

  const day = localDay(scheduled);
  const target = localDay(scheduled + 24 * HOUR);
  const cutoff = Date.parse(day + "T17:00:00-03:00");
  const record = {
    ...base,
    region: REGION,
    target_date: target,
    decision_deadline_at: iso(cutoff),
    mode: "research",
    validated: false,
    status: "cutoff_missed",
    issued_at: null,
    cams: {source: CAMS_URL, status: "not_checked"},
    observations: {source: IAT_QUERY.href, status: "not_checked", rows: []},
    persistence: {status: "observation_definition_unverified", pm25_ug_m3: null},
  };
  if (started >= scheduled && started < cutoff) {
    const [cams, observations] = await Promise.all([
      capture(CAMS_URL, (payload, {receivedAt}) => forecastForDay(payload, {day, target, receivedAt}), options),
      readObservations(),
    ]);
    const finished = options.now();
    record.observations = observations;
    if (finished >= cutoff) {
      const {pm25_ug_m3, ...provenance} = cams;
      record.cams = {source: CAMS_URL, ...provenance, status: "cutoff_missed"};
    } else {
      record.cams = {source: CAMS_URL, ...cams};
      record.status = cams.status === "available" ? "issued" : "no_cams";
      if (record.status === "issued") record.issued_at = iso(finished);
    }
  }
  await archiveRecord(options.archive, "v1/d1/" + target + ".json", record);
}

export default {
  async scheduled(event, env) {
    await runPilot(event, {
      archive: env.PILOT_ARCHIVE,
      now: Date.now,
      fetchJson: (url) => fetch(url, {cache: "no-store", signal: AbortSignal.timeout(12000)}),
    });
  },
};
