import {
  backendPathForLog,
  describeFetchFailure,
  formatBackendFailure,
  type FailureLogger,
} from "./api/backend-request.ts";
import { fetchBackend } from "./api/backend-dispatcher.ts";

export interface HealthProbeResult {
  ok: boolean;
  reason?: "unreachable" | "unhealthy";
}

export interface HealthProbeOptions {
  fetchImpl?: (input: string, init?: RequestInit) => Promise<Response>;
  now?: () => number;
  cacheTtlMs?: number;
  timeoutMs?: number;
  log?: FailureLogger;
}

const DEFAULT_CACHE_TTL_MS = 2_500;
const DEFAULT_TIMEOUT_MS = 3_000;

export function createHealthProbe(options: HealthProbeOptions = {}) {
  const fetchImpl = options.fetchImpl ?? ((input, init) => fetchBackend(input, init ?? {}));
  const now = options.now ?? (() => Date.now());
  const cacheTtlMs = options.cacheTtlMs ?? DEFAULT_CACHE_TTL_MS;
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  // Readiness of an unavailable backend is expected during its restart and is
  // already visible through the health endpoint and `/503`. Keep it out of the
  // warning report, which is reserved for application warnings.
  const log = options.log ?? ((line: string) => console.info(line));

  let cached: { result: HealthProbeResult; expiresAt: number } | null = null;
  let inFlight: Promise<HealthProbeResult> | null = null;

  async function run(url: string): Promise<HealthProbeResult> {
    const controller = new AbortController();
    const timeout = setTimeout(
      () => controller.abort(new DOMException("Backend response timed out", "TimeoutError")),
      timeoutMs,
    );
    const startedAt = now();

    try {
      const response = await fetchImpl(url, { signal: controller.signal, cache: "no-store" });
      return response.ok ? { ok: true } : { ok: false, reason: "unhealthy" };
    } catch (error) {
      log(formatBackendFailure({
        source: "health-probe",
        method: "GET",
        path: backendPathForLog(url),
        elapsedMs: now() - startedAt,
        cause: describeFetchFailure(error),
      }));
      return { ok: false, reason: "unreachable" };
    } finally {
      clearTimeout(timeout);
    }
  }

  return async function probe(url: string): Promise<HealthProbeResult> {
    const currentTime = now();
    if (cached && cached.expiresAt > currentTime) return cached.result;
    if (inFlight) return inFlight;

    inFlight = run(url)
      .then((result) => {
        cached = { result, expiresAt: now() + cacheTtlMs };
        return result;
      })
      .finally(() => {
        inFlight = null;
      });

    return inFlight;
  };
}
