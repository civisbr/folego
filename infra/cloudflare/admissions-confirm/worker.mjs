const admissionsWorkflow = "admissions-pilot.yml";
const forecastWorkflow = "pm25.yml";
const workflowBase = "https://api.github.com/repos/civisbr/folego/actions/workflows/";

function dispatchFor(controller) {
  // Accept the previous daily expression during deployment propagation.
  if (controller.cron === "7 9 * * *") {
    return { workflow: admissionsWorkflow, operation: "daily" };
  }
  if (controller.cron === "37 10 * * *") {
    return { workflow: admissionsWorkflow, operation: "confirm" };
  }
  if (controller.cron === "7 9,11 * * *") {
    const hour = new Date(controller.scheduledTime).getUTCHours();
    if (hour === 9) return { workflow: admissionsWorkflow, operation: "daily" };
    if (hour === 11) return { workflow: forecastWorkflow };
  }
  throw new Error("Unexpected Fôlego workflow schedule");
}

export default {
  async scheduled(controller, env) {
    const { workflow, operation } = dispatchFor(controller);
    if (!env.GITHUB_ACTIONS_TOKEN) {
      throw new Error("Missing GITHUB_ACTIONS_TOKEN binding");
    }

    const body = operation ? { ref: "main", inputs: { operation } } : { ref: "main" };
    const response = await fetch(workflowBase + workflow + "/dispatches", {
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
      body: JSON.stringify(body),
    });

    if (response.status === 204) {
      console.log(JSON.stringify({ event: "dispatch_accepted", workflow, operation }));
      return;
    }
    if (response.status !== 200) {
      throw new Error(`GitHub rejected the ${workflow} dispatch (HTTP ${response.status})`);
    }

    const { workflow_run_id: runId } = await response.json();
    if (!Number.isSafeInteger(runId) || runId <= 0) {
      throw new Error("GitHub accepted the dispatch without a valid run ID");
    }
    console.log(JSON.stringify({ event: "dispatch_accepted", workflow, operation, runId }));
  },
};
