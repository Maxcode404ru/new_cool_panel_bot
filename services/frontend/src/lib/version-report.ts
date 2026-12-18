import "server-only";
import { buildBackendUrl } from "./api/backend-url.ts";
import { fetchBackend } from "./api/backend-dispatcher.ts";
import { backendPathForLog, describeFetchFailure, formatBackendFailure } from "./api/backend-request.ts";
import { FRONTEND_VERSION } from "./app-version.ts";

const REPORT_ATTEMPTS = 3;
const REPORT_TIMEOUT_MS = 5_000;
const RETRY_DELAYS_MS = [0, 500, 1_500];

function backendVersionUrl(): string {
  const backendUrl = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8080";
  return buildBackendUrl(backendUrl, "/system/version");
}

async function wait(ms: number): Promise<void> {
  if (ms === 0) return;
  await new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Reports the running frontend version to the backend without making the
 * internal credential available to browser code. A failed report is
 * intentionally non-fatal: startup and user requests must keep working when
 * the backend is temporarily unavailable.
 */
export async function reportFrontendVersion(): Promise<void> {
  const internalKey = process.env.INTERNAL_API_KEY?.trim();
  if (!internalKey) {
    console.warn("[version-report] INTERNAL_API_KEY is not configured; frontend version report skipped");
    return;
  }

  for (let attempt = 0; attempt < REPORT_ATTEMPTS; attempt += 1) {
    await wait(RETRY_DELAYS_MS[attempt] ?? 0);
    const controller = new AbortController();
    const timeout = setTimeout(
      () => controller.abort(new DOMException("Backend response timed out", "TimeoutError")),
      REPORT_TIMEOUT_MS,
    );
    const startedAt = Date.now();

    try {
      const response = await fetchBackend(backendVersionUrl(), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Key": internalKey,
        },
        body: JSON.stringify({ service: "frontend", version: FRONTEND_VERSION }),
        cache: "no-store",
        signal: controller.signal,
      });

      if (response.ok) {
        console.info(`[version-report] frontend ${FRONTEND_VERSION} reported`);
        return;
      }

      console.warn(`[version-report] backend returned HTTP ${response.status} (attempt ${attempt + 1}/${REPORT_ATTEMPTS})`);
    } catch (error) {
      // A backend restart during a coordinated update is expected; keep the
      // network failure informational so it does not raise a warning report.
      console.info(formatBackendFailure({
        source: "version-report",
        method: "POST",
        path: backendPathForLog(backendVersionUrl()),
        elapsedMs: Date.now() - startedAt,
        cause: describeFetchFailure(error),
        attempt: { number: attempt + 1, of: REPORT_ATTEMPTS, retrying: attempt + 1 < REPORT_ATTEMPTS },
      }));
    } finally {
      clearTimeout(timeout);
    }
  }

  console.info("[version-report] frontend version report failed; continuing startup");
}
