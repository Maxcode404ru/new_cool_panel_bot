interface InternalPaymentOperation {
  provider?: string | null;
  payment_type?: string | null;
  history_source?: string | null;
  type?: string | null;
}

const INTERNAL_PROVIDERS = new Set([
  "balance", "promo", "cashback", "bonus", "support", "referral_reward", "gift",
  "stars_refund", "gift_refund",
]);

export function isInternalPaymentOperation(operation: InternalPaymentOperation): boolean {
  const internalProvider = operation.provider != null && INTERNAL_PROVIDERS.has(operation.provider);
  return internalProvider
    || operation.payment_type === "promo"
    || operation.history_source != null
    || operation.type === "promo"
    || operation.type === "admin_adjustment";
}
