import { configurationProblems } from "@/lib/env-config";
import { filterClientDisconnectRenderErrors } from "@/lib/render-disconnect-log";
import { reportFrontendVersion } from "@/lib/version-report";

function timestamp(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  const time = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
  const date = `${pad(now.getDate())}.${pad(now.getMonth() + 1)}.${now.getFullYear()}`;
  return `${time} ${date}`;
}

export async function register() {
  if (process.env.NEXT_RUNTIME !== "nodejs") {
    return;
  }

  const problems = configurationProblems(process.env);
  if (problems.length > 0) {
    for (const problem of problems) {
      console.error(`[${timestamp()}] CONFIGURATION ERROR: ${problem}`);
    }
    process.exit(1);
  }

  filterClientDisconnectRenderErrors();
  const { installFrontendWarningReporter } = await import("@/lib/frontend-log-report");
  installFrontendWarningReporter();
  void reportFrontendVersion();
}
