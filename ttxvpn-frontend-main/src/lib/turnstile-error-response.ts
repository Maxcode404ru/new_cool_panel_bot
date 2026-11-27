import { NextResponse } from "next/server";
import { BackendError } from "@/lib/api/client";
import { getTurnstileChallenge } from "@/lib/turnstile";
import { retryAfterHeaders } from "@/lib/response-status";
import { apiErrorResponse } from "@/lib/api-error-response";

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function turnstileErrorResponse(error: unknown): NextResponse | null {
  if (!(error instanceof BackendError) || (error.status !== 429 && error.status !== 403)) return null;
  const challenge = getTurnstileChallenge(error.detail);
  if (!challenge) return null;

  const source = isRecord(error.detail) ? error.detail : {};
  const detail = typeof source.detail === "string"
    ? source.detail
    : error.status === 403 ? "turnstile_required" : "rate_limit_exceeded";
  return apiErrorResponse(
    error,
    {
      detail,
      captcha_required: true,
      captcha_challenge: challenge,
      ...(error.errorNumber ? { error_number: error.errorNumber } : {}),
    },
    {
      status: error.status,
      headers: retryAfterHeaders(error.retryAfterSeconds),
    },
  );
}
