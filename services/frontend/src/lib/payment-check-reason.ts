export type PaymentCheckReasonKey = "check_reason_amount_mismatch" | "check_reason_provider_failed";

const AMOUNT_MISMATCH_SUFFIX = "_payment_amount_mismatch";

/**
 * Stable backend check reason to localized copy key. Unknown values stay hidden
 * so a provider-specific diagnostic never reaches the user as raw text.
 */
export function paymentCheckReasonKey(reason: unknown): PaymentCheckReasonKey | null {
  if (typeof reason !== "string") return null;
  if (reason.length > AMOUNT_MISMATCH_SUFFIX.length && reason.endsWith(AMOUNT_MISMATCH_SUFFIX)) {
    return "check_reason_amount_mismatch";
  }
  if (reason === "provider_check_failed") return "check_reason_provider_failed";
  return null;
}

const DEFINITIVE_STATUSES = new Set([
  "pending",
  "processing",
  "completed",
  "failed",
  "cancelled",
  "wrong_amount",
  "refunded",
]);

/**
 * Keep the last known reason across cooldowns, unrecognized statuses and
 * unknown `error` payloads. A definitive provider answer means the failure is
 * no longer current.
 */
export function nextPaymentCheckReason(
  current: PaymentCheckReasonKey | null,
  status: unknown,
  reason: unknown
): PaymentCheckReasonKey | null {
  if (status === "error") return paymentCheckReasonKey(reason) ?? current;
  if (typeof status === "string" && DEFINITIVE_STATUSES.has(status)) return null;
  return current;
}
