import { NextResponse } from "next/server";
import { BackendError } from "@/lib/api/client";
import { paymentCreationRetrySeconds } from "@/lib/payment-status";
import { apiErrorResponse } from "@/lib/api-error-response";

/** Forward timing without exposing provider response bodies. Turnstile is handled first. */
export function paymentCooldownResponse(error: unknown): NextResponse | null {
  if (!(error instanceof BackendError) || error.status !== 429) return null;
  const seconds = paymentCreationRetrySeconds({ detail: error.detail, retry_after: error.retryAfterSeconds });
  return apiErrorResponse(
    error,
    {
      error: "payment_cooldown",
      ...(seconds !== null ? { retry_after: seconds } : {}),
      ...(error.errorNumber ? { error_number: error.errorNumber } : {}),
    },
    {
      status: 429,
      ...(seconds !== null ? { headers: { "Retry-After": String(seconds) } } : {}),
    },
  );
}
