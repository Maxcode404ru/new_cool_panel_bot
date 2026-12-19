export type BalanceRefundLabelKey = "stars_refund_label" | "gift_refund_label";

const REFUND_PROVIDERS = new Map<string, BalanceRefundLabelKey>([
  ["stars_refund", "stars_refund_label"],
  ["gift_refund", "gift_refund_label"],
]);

export function isBalanceRefundProvider(provider: string | null | undefined): boolean {
  return balanceRefundLabelKey(provider) !== null;
}

export function balanceRefundLabelKey(provider: string | null | undefined): BalanceRefundLabelKey | null {
  return typeof provider === "string" ? REFUND_PROVIDERS.get(provider) ?? null : null;
}

export interface BalanceHistoryCreditSource {
  provider?: string | null;
  history_source?: string | null;
}

const CREDIT_HISTORY_SOURCES = new Set(["cashback", "bonus", "support", "referral_reward"]);

/** Positive balance entries that should be prefixed with a plus sign. */
export function isBalanceHistoryCredit(item: BalanceHistoryCreditSource): boolean {
  return isBalanceRefundProvider(item.provider) || CREDIT_HISTORY_SOURCES.has(item.history_source ?? "");
}
