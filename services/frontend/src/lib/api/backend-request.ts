// Transport layer under `backendFetch`: bounds how long the frontend waits for
// backend response headers, retries idempotent reads once, recognises
// reverse-proxy failures and logs why a request failed. Kept free of Next.js
// imports so it can be unit-tested directly.

import { fetchBackend } from "./backend-dispatcher.ts";

export const DEFAULT_BACKEND_TIMEOUT_MS = 15_000;
// Backend nginx buffers request bodies, so for a multipart upload the bound
// covers the transfer and processing; matches its 60 s proxy timeouts.
export const BACKEND_UPLOAD_TIMEOUT_MS = 60_000;

// Time a GET keeps back from its first attempt so a frozen connection can be
// retried on a fresh one (15 s bound: 10 s + 5 s). Shorter bounds, such as
// cabinet sections with a fallback, give the first attempt the whole bound and
// retry only after a fast network error.
const TIMEOUT_RETRY_RESERVE_MS = 5_000;
const MIN_RETRY_BUDGET_MS = 500;
const MAX_CAUSE_LENGTH = 200;
const PROXY_FAILURE_STATUSES = new Set([502, 503, 504]);

export type FetchImpl = (input: string, init: RequestInit) => Promise<Response>;
export type FailureLogger = (line: string) => void;

export interface BackendRequestOptions {
  timeoutMs?: number;
  fetchImpl?: FetchImpl;
  log?: FailureLogger;
  now?: () => number;
  timeoutRetryReserveMs?: number;
}

/** The backend could not be reached; `backendFetch` maps it to the `/503` flow. */
export class BackendRequestFailedError extends Error {
  readonly reason: string;

  constructor(reason: string) {
    super(`Backend request failed: ${reason}`);
    this.name = "BackendRequestFailedError";
    this.reason = reason;
  }
}

function timeoutReason(): DOMException {
  return new DOMException("Backend response timed out", "TimeoutError");
}

/**
 * Backend errors are JSON (including `503 maintenance_active`); an HTML or
 * empty 502/503/504 comes from the reverse proxy in front of it, e.g. nginx
 * while the backend restarts.
 */
export function isProxyFailureResponse(response: Pick<Response, "status" | "headers">): boolean {
  if (!PROXY_FAILURE_STATUSES.has(response.status)) return false;
  const contentType = response.headers.get("content-type")?.toLowerCase() ?? "";
  return !contentType.includes("json");
}

type ErrorLike = { name?: unknown; code?: unknown; message?: unknown; cause?: unknown };

function asErrorLike(value: unknown): ErrorLike | null {
  return value !== null && typeof value === "object" ? (value as ErrorLike) : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

/**
 * Names why a fetch threw: undici puts the socket/DNS/TLS failure into
 * `cause` (`UND_ERR_SOCKET`, `ECONNRESET`, `EAI_AGAIN`, …); aborts surface as
 * `AbortError`/`TimeoutError`.
 */
export function describeFetchFailure(error: unknown): string {
  const outer = asErrorLike(error);
  const cause = asErrorLike(outer?.cause);
  const source = cause && (text(cause.code) || text(cause.message)) ? cause : outer;
  if (!source) return "unknown error";

  const name = text(source.name);
  const label = text(source.code) || (name === "AbortError" || name === "TimeoutError" ? name : "") || name || "Error";
  const message = text(source.message);
  const description = message && message !== label ? `${label} ${message}` : label;
  return description.length > MAX_CAUSE_LENGTH ? `${description.slice(0, MAX_CAUSE_LENGTH)}…` : description;
}

/** Backend path for logs: never the query string, which may carry tokens. */
export function backendPathForLog(url: string): string {
  try {
    return new URL(url).pathname;
  } catch {
    return url.split(/[?#]/, 1)[0] ?? "";
  }
}

export function formatBackendFailure(fields: {
  source: string;
  method: string;
  path: string;
  elapsedMs: number;
  cause: string;
  attempt?: { number: number; of: number; retrying: boolean };
}): string {
  const { source, method, path, elapsedMs, cause, attempt } = fields;
  const attemptNote = attempt && attempt.of > 1
    ? ` (attempt ${attempt.number}/${attempt.of}${attempt.retrying ? ", retrying" : ""})`
    : "";
  return `[${source}] ${method} ${path} failed after ${Math.round(elapsedMs)} ms${attemptNote}: ${cause}`;
}

/**
 * Sends one backend request. Response headers must arrive within `timeoutMs`
 * (default 15 s); the body is not bounded, so SSE streams keep running. A GET
 * that throws, or times out while at least 5 s of the bound remain, is retried
 * once on a new connection within the same bound. Proxy failures, network
 * errors and timeouts are logged and raised as `BackendRequestFailedError`; a
 * caller-side abort is raised without logging.
 */
export async function requestBackend(
  url: string,
  init: RequestInit,
  options: BackendRequestOptions = {},
): Promise<Response> {
  const fetchImpl = options.fetchImpl ?? fetchBackend;
  // Reachability failures are operational, not application warnings: a backend
  // restart and the following SSE reconnects are expected. `console.warn` is
  // forwarded by `frontend-log-report.ts` and would raise an error alert, so
  // keep the diagnostic in the container log at the informational level.
  const log = options.log ?? ((line) => console.info(line));
  const now = options.now ?? (() => Date.now());
  const boundMs = Math.max(1, options.timeoutMs ?? DEFAULT_BACKEND_TIMEOUT_MS);
  const method = (init.method ?? "GET").toUpperCase();
  const attempts = method === "GET" ? 2 : 1;
  const callerSignal = init.signal ?? undefined;
  const path = backendPathForLog(url);
  const reserveMs = options.timeoutRetryReserveMs ?? TIMEOUT_RETRY_RESERVE_MS;
  const firstAttemptMs = attempts > 1 && boundMs >= 3 * reserveMs ? boundMs - reserveMs : boundMs;
  const startedAt = now();

  for (let attempt = 1; ; attempt += 1) {
    const remainingMs = boundMs - (now() - startedAt);
    const attemptMs = attempt === 1 ? firstAttemptMs : remainingMs;
    const deadline = new AbortController();
    const timer = setTimeout(() => deadline.abort(timeoutReason()), Math.max(1, attemptMs));
    const signal = callerSignal ? AbortSignal.any([callerSignal, deadline.signal]) : deadline.signal;
    const attemptStartedAt = now();

    let response: Response;
    try {
      response = await fetchImpl(url, { ...init, signal });
    } catch (error) {
      if (callerSignal?.aborted) throw new BackendRequestFailedError("request cancelled");
      const cause = describeFetchFailure(error);
      const retrying = attempt < attempts
        && boundMs - (now() - startedAt) >= Math.min(MIN_RETRY_BUDGET_MS, boundMs / 4);
      log(formatBackendFailure({
        source: "backend-fetch",
        method,
        path,
        elapsedMs: now() - attemptStartedAt,
        cause,
        attempt: { number: attempt, of: attempts, retrying },
      }));
      if (retrying) continue;
      throw new BackendRequestFailedError(cause);
    } finally {
      clearTimeout(timer);
    }

    if (isProxyFailureResponse(response)) {
      await response.body?.cancel().catch(() => {});
      const cause = `HTTP ${response.status} from reverse proxy`;
      log(formatBackendFailure({ source: "backend-fetch", method, path, elapsedMs: now() - attemptStartedAt, cause }));
      throw new BackendRequestFailedError(cause);
    }
    return response;
  }
}
