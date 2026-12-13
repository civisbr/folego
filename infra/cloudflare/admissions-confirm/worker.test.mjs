import assert from "node:assert/strict";
import test from "node:test";

import worker from "./worker.mjs";

test("routes the morning CAMS dispatch and preserves both admissions runs", async (t) => {
  const cases = [
    ["7 9,11 * * *", "09:07", "admissions-pilot.yml", { operation: "daily" }],
    ["7 9,11 * * *", "11:07", "pm25.yml", undefined],
    ["37 10 * * *", "10:37", "admissions-pilot.yml", { operation: "confirm" }],
    ["7 9 * * *", "09:07", "admissions-pilot.yml", { operation: "daily" }],
  ];
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 204 }));
  for (const [cron, time, workflow, inputs] of cases) {
    await worker.scheduled(
      { cron, scheduledTime: Date.parse("2026-12-13T" + time + ":51Z") },
      { GITHUB_ACTIONS_TOKEN: "synthetic" },
    );
    const [url, request] = fetch.mock.calls.at(-1).arguments;
    assert.equal(url, "https://api.github.com/repos/civisbr/folego/actions/workflows/" + workflow + "/dispatches");
    assert.equal(request.method, "POST");
    assert.equal(request.headers.Authorization, "Bearer synthetic");
    assert.deepEqual(JSON.parse(request.body), inputs ? { ref: "main", inputs } : { ref: "main" });
  }
  await assert.rejects(
    worker.scheduled({ cron: "0 0 * * *" }, { GITHUB_ACTIONS_TOKEN: "synthetic" }),
    /Unexpected/,
  );
  assert.equal(fetch.mock.callCount(), cases.length);
});
