const operations = new Map([
  ["7 9 * * *", "daily"],
  ["37 10 * * *", "confirm"],
]);
const DISPATCH_URL =
  "https://api.github.com/repos/civisbr/folego/actions/workflows/admissions-pilot.yml/dispatches";

export default {
  async scheduled(controller, env) {
    const operation = operations.get(controller.cron);
    if (!operation) {
      throw new Error("Unexpected admissions pilot schedule");
    }
    if (!env.GITHUB_ACTIONS_TOKEN) {
      throw new Error("Missing GITHUB_ACTIONS_TOKEN binding");
    }

    const response = await fetch(DISPATCH_URL, {
      method: "POST",
      redirect: "manual",
      signal: AbortSignal.timeout(15000),
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${env.GITHUB_ACTIONS_TOKEN}`,
        "Content-Type": "application/json",
        "User-Agent": "folego-admissions-confirm",
        "X-GitHub-Api-Version": "2026-03-10",
      },
      body: JSON.stringify({ ref: "main", inputs: { operation } }),
    });

    if (response.status === 204) {
      console.log(JSON.stringify({ event: "dispatch_accepted", operation }));
      return;
    }
    if (response.status !== 200) {
      throw new Error(`GitHub rejected the admissions pilot dispatch (HTTP ${response.status})`);
    }

    const { workflow_run_id: runId } = await response.json();
    if (!Number.isSafeInteger(runId) || runId <= 0) {
      throw new Error("GitHub accepted the dispatch without a valid run ID");
    }
    console.log(JSON.stringify({ event: "dispatch_accepted", operation, runId }));
  },
};
