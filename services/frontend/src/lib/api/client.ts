import "server-only";
import { cookies, headers as requestHeaders } from "next/headers";
import { buildBackendUrl } from "./backend-url";
import { requestBackend } from "./backend-request";
import {
  buildBackendForwardingHeaders,
  OUTBOUND_REQUEST_CONTEXT_HEADERS,
} from "@/lib/request-forwarding";
import { TURNSTILE_CLEARANCE_COOKIE_NAME, TURNSTILE_CLEARANCE_HEADER } from "@/lib/turnstile";
import { getTurnstileChallenge } from "@/lib/turnstile";
import { parseRetryAfterSeconds } from "@/lib/response-status";
import { boxErrorDetail, unboxErrorDetail } from "./error-number-context";

// ── Constants ────────────────────────────────────────────────────────────

export const BACKEND_URL = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8080";

// ── Errors ───────────────────────────────────────────────────────────────

export class BackendError extends Error {
  public readonly errorNumber: string | null;
  public detail?: unknown;

  constructor(
    public status: number,
    message: string,
    detail?: unknown,
    public retryAfterSeconds: number | null = null
  ) {
    super(message);
    this.name = "BackendError";
    const unboxed = unboxErrorDetail(detail);
    this.detail = unboxed.detail;
    this.errorNumber = unboxed.errorNumber;
  }
}

/** Response headers for an API proxy that re-wraps a backend error. */
export function errorNumberHeaders(error: unknown): Record<string, string> | undefined {
  return error instanceof BackendError && error.errorNumber
    ? { "X-Error-Number": error.errorNumber }
    : undefined;
}

export class BackendUnreachableError extends Error {
  constructor() {
    super("Backend unreachable");
    this.name = "BackendUnreachableError";
  }
}

async function readErrorPayload(res: Response): Promise<unknown> {
  try {
    return await res.json();
  } catch {
    return undefined;
  }
}

function errorDetailFromPayload(body: unknown): unknown {
  if (getTurnstileChallenge(body)) return body;
  if (body && typeof body === "object" && "detail" in body) {
    return (body as { detail: unknown }).detail;
  }
  return undefined;
}

export async function readErrorDetail(res: Response): Promise<unknown> {
  return boxErrorDetail(errorDetailFromPayload(await readErrorPayload(res)), res.headers);
}

export async function readErrorDetailUnknown(res: Response): Promise<unknown> {
  return boxErrorDetail(errorDetailFromPayload(await readErrorPayload(res)), res.headers);
}

// ── Fetch helper ─────────────────────────────────────────────────────────

type BackendFetchInit = RequestInit & {
  token?: string;
  forwardClientContext?: boolean;
  /** Bound for response headers; defaults to 15 s (see `requestBackend`). */
  timeoutMs?: number;
};

async function getBackendRequestContextHeaders(): Promise<Record<string, string>> {
  try {
    const headers = buildBackendForwardingHeaders(await requestHeaders());
    const clearance = (await cookies()).get(TURNSTILE_CLEARANCE_COOKIE_NAME)?.value;
    if (clearance) headers[TURNSTILE_CLEARANCE_HEADER] = clearance;
    return headers;
  } catch {
    // Startup, background, and test calls have no browser request context.
    return {};
  }
}

export async function backendFetch(
  path: string,
  init: BackendFetchInit = {}
): Promise<Response> {
  const { token, headers, forwardClientContext = true, timeoutMs, ...rest } = init;
  const hasCustomCaching = "cache" in rest || "next" in rest;
  // FormData bodies (ticket image uploads) must not get a manual Content-Type —
  // fetch needs to generate the multipart boundary itself.
  const isFormData = rest.body instanceof FormData;
  try {
    const outgoingHeaders = new Headers();
    if (!isFormData) outgoingHeaders.set("Content-Type", "application/json");
    if (token) outgoingHeaders.set("Authorization", `Bearer ${token}`);
    for (const [name, value] of new Headers(headers)) {
      outgoingHeaders.set(name, value);
    }
    for (const name of OUTBOUND_REQUEST_CONTEXT_HEADERS) {
      outgoingHeaders.delete(name);
    }
    if (forwardClientContext) {
      for (const [name, value] of Object.entries(await getBackendRequestContextHeaders())) {
        outgoingHeaders.set(name, value);
      }
    }

    const response = await requestBackend(
      buildBackendUrl(BACKEND_URL, path),
      {
        ...rest,
        headers: outgoingHeaders,
        ...(hasCustomCaching ? {} : { cache: "no-store" }),
      },
      { timeoutMs },
    );
    if (response.status === 429 || response.status === 403) {
      const payload = await response.clone().json().catch(() => null);
      if (getTurnstileChallenge(payload)) {
        throw new BackendError(
          response.status,
          "Turnstile verification required",
          boxErrorDetail(payload, response.headers),
          parseRetryAfterSeconds(response.headers.get("retry-after")),
        );
      }
    }
    return response;
  } catch (error) {
    if (error instanceof BackendError) throw error;
    // Network errors, timeouts and reverse-proxy 502/503/504 are logged by
    // `requestBackend` and all lead to the `/503` flow.
    throw new BackendUnreachableError();
  }
}
