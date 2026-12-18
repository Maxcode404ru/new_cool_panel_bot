import { parseRetryAfterSeconds } from "./response-status.ts";

export function paymentCheckDelaySeconds(status: number, body: unknown, retryAfter: string | null): number {
  if (body && typeof body === "object" && "status" in body && body.status === "cooldown" && "retry_after" in body) {
    const seconds = body.retry_after;
    if (typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0) return Math.min(86400, Math.ceil(seconds));
  }
  return status === 429 ? parseRetryAfterSeconds(retryAfter) ?? 5 : 5;
}
