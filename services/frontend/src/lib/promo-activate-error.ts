import { isAccountChangedRetry } from "./payment-errors.ts";

export type PromoActivateErrorKey = "gift_review_required" | "account_changed_retry" | "generic_error";

/**
 * Localized outcome for a failed promo/gift activation. A held gift being
 * reviewed and a concurrently changed account are distinct temporary states;
 * every other failure stays generic.
 */
export function promoActivateErrorKey(status: number, detail: unknown): PromoActivateErrorKey {
  if (status === 503 && detail === "gift_review_required") return "gift_review_required";
  if (isAccountChangedRetry(status, detail)) return "account_changed_retry";
  return "generic_error";
}
