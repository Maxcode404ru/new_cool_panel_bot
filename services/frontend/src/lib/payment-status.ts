import { parseRetryAfterSeconds } from "./response-status.ts";

export type PaymentDisplayStatus = "waiting" | "processing" | "approved" | "cancelled" | "attention" | "refunded";

export const PAYMENT_RECREATE_STORAGE_KEY = "twentur-payment-recreate-at";
const TERMINAL_BACKEND_STATUSES = new Set(["completed", "failed", "cancelled", "wrong_amount", "refunded"]);

export function isTerminalPaymentStatus(status: unknown): boolean {
  return typeof status === "string" && TERMINAL_BACKEND_STATUSES.has(status);
}

/** Network/provider errors and check cooldowns never cancel a payment. */
export function nextPaymentStatus(current: PaymentDisplayStatus, status: unknown): PaymentDisplayStatus {
  if (current === "approved" || current === "cancelled" || current === "attention" || current === "refunded") return current;
  switch (status) {
    case "completed": return "approved";
    case "failed": return "cancelled";
    case "cancelled": return "cancelled";
    case "wrong_amount": return "attention";
    case "refunded": return "refunded";
    case "processing": return "processing";
    default: return current;
  }
}

export function paymentCreationRetrySeconds(body: unknown, retryAfter: string | null = null): number | null {
  const header = parseRetryAfterSeconds(retryAfter);
  if (header !== null) return header;
  if (!body || typeof body !== "object") return null;
  const { detail, retry_after } = body as { detail?: unknown; retry_after?: unknown };
  if (typeof retry_after === "number" && Number.isFinite(retry_after) && retry_after >= 0) return Math.min(86400, Math.max(1, Math.ceil(retry_after)));
  const match = typeof detail === "string" ? /^cooldown:(\d+)$/.exec(detail) : null;
  return match ? Math.min(86400, Math.max(1, Number(match[1]))) : null;
}

export function invoiceRecreationSeconds(body: { recreate_after_seconds?: unknown }): number {
  const value = body.recreate_after_seconds;
  // Current product setting is one minute; backend metadata overrides it.
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? Math.min(86400, Math.ceil(value)) : 60;
}

export function countdownSeconds(until: number, now: number): number {
  return Math.max(0, Math.ceil((until - now) / 1000));
}

const RFC3339_WITH_OFFSET = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/i;

/** Epoch ms of a provider link expiry; only explicit offsets, so the client time zone never matters. */
export function paymentLinkExpiresAt(value: unknown): number | null {
  if (typeof value !== "string" || !RFC3339_WITH_OFFSET.test(value)) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

export function formatCountdown(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = String(total % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}
