import assert from "node:assert/strict";
import test from "node:test";
import { forecastForDay, runPilot } from "./worker.mjs";

const scheduled = Date.parse("2026-12-31T19:30:00Z");
const started = scheduled + 2000;
const today = "2026-12-31";
const tomorrow = "2027-01-01";
const forecast = {
  schema_version: "1.0",
  mode: "research",
  validated: false,
  issue: "synthetic",
  issued_on: today,
  generated_at: "2026-12-31T13:00:00+00:00",
  unit: "µg/m³",
  local_day: "UTC-3; mean of the eight 3-hourly forecast steps of each local day",
  weighting: "WorldPop 2020 population",
  dates: [today, tomorrow, "2027-01-02"],
  regions: [{code: "99999", pm25: [1, 2, 3]}, {code: "41002", pm25: [4, 19, 6]}],
};
const bulletin = {features: [
  {attributes: {estacao: "CIC", hora: started - 3600000, poluente: "MP2,5 ",
    conc: "6 ", mp2_5_iqa: 14, chave_conc: "synthetic"}},
  {attributes: {estacao: "CIC", hora: started - 7200000, poluente: "O3",
    conc: "35", mp2_5_iqa: 12, chave_conc: "synthetic"}},
  {attributes: {estacao: "elsewhere", hora: started - 3600000, conc: "9"}},
  {attributes: {estacao: "CIC", hora: started - 10800000, poluente: "MP2,5 ",
    conc: null, mp2_5_iqa: 14, chave_conc: "synthetic"}},
]};

function harness({time = started, cams = forecast, iat = bulletin} = {}) {
  const reads = [];
  const objects = new Map();
  const writes = [];
  return {
    reads, objects, writes,
    options: {
      now: () => time,
      fetchJson: async (url) => {
        reads.push(url);
        const content = url.includes("github") ? cams : iat;
        if (content === null) throw new Error("source failed");
        return Response.json(content);
      },
      archive: {
        async put(key, value, options) {
          writes.push(key);
          assert.equal(options.onlyIf.get("If-None-Match"), "*");
          if (objects.has(key)) return null;
          objects.set(key, JSON.parse(value));
          return {};
        },
      },
    },
  };
}

test("selects the current run's D1 and rejects stale, mislabeled and future data", () => {
  const input = {day: today, target: tomorrow, receivedAt: started};
  assert.equal(forecastForDay(forecast, input).pm25_ug_m3, 19);
  for (const [patch, reason] of [
    [{issued_on: "2026-12-30"}, "stale_run"],
    [{dates: [tomorrow, "2027-01-02"]}, "invalid_d1"],
    [{validated: true}, "unexpected_schema"],
    [{unit: "mg/m³"}, "unexpected_schema"],
    [{generated_at: "2026-12-31T23:00:00Z"}, "invalid_generation_time"],
    [{regions: [{code: "41002", pm25: [4, null, 6]}]}, "invalid_regional_value"],
  ]) {
    assert.equal(forecastForDay({...forecast, ...patch}, input).status, reason);
  }
});

test("archives a private D1 with real timestamps and leaves persistence unset", async () => {
  const run = harness();
  const event = {cron: "30 19 * * *", scheduledTime: scheduled};
  await runPilot(event, run.options);
  const record = run.objects.get("v1/d1/2027-01-01.json");
  assert.equal(record.cams.pm25_ug_m3, 19);
  assert.equal(record.target_date, tomorrow);
  assert.equal(record.issued_at, "2026-12-31T19:30:02.000Z");
  assert.equal(record.cams.received_at, record.issued_at);
  assert.match(record.cams.payload_sha256, /^[a-f0-9]{64}$/);
  assert.equal(record.persistence.pm25_ug_m3, null);
  assert.equal(record.observations.rows.length, 3);
  assert.deepEqual(record.observations.rows.map(row => row.conc), ["6 ", "35", null]);
  assert.equal(record.observations.rows[1].poluente, "O3");

  await runPilot(event, run.options);
  assert.equal(run.objects.get("v1/d1/2027-01-01.json"), record);
});

test("records a late invocation without reading or issuing a backdated forecast", async () => {
  const run = harness({time: Date.parse("2027-01-01T01:00:00Z")});
  await runPilot({cron: "30 19 * * *", scheduledTime: scheduled}, run.options);
  assert.deepEqual(run.reads, []);
  assert.equal(run.objects.get("v1/d1/2027-01-01.json").status, "cutoff_missed");
  assert.equal(run.objects.get("v1/d1/2027-01-01.json").issued_at, null);
});

test("preserves source availability and never promotes a late response to D1", async () => {
  const failed = harness({cams: null});
  const event = {cron: "30 19 * * *", scheduledTime: scheduled};
  await runPilot(event, failed.options);
  const record = failed.objects.get("v1/d1/2027-01-01.json");
  assert.equal(record.status, "no_cams");
  assert.equal(record.observations.rows.length, 3);

  const slow = harness();
  let time = started;
  slow.options.now = () => time;
  const fetchJson = slow.options.fetchJson;
  slow.options.fetchJson = async (url) => {
    time = Date.parse("2026-12-31T20:00:00Z");
    return fetchJson(url);
  };
  await runPilot(event, slow.options);
  const late = slow.objects.get("v1/d1/2027-01-01.json");
  assert.equal(late.status, "cutoff_missed");
  assert.equal(late.issued_at, null);
  assert.equal(late.cams.pm25_ug_m3, undefined);
});

test("an observation-only slot reads the bulletin and records a source failure", async () => {
  const run = harness({iat: null});
  await runPilot({cron: "17 */2 * * *", scheduledTime: scheduled}, run.options);
  assert.equal(run.reads.length, 1);
  const snapshot = run.objects.get("v1/iat/2026-12-31T19:30:00.000Z.json");
  assert.equal(snapshot.observations.status, "source_error");
  assert.deepEqual(snapshot.observations.rows, []);
});
