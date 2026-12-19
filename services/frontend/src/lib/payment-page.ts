const PAYMENT_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Canonical lowercase payment UUID; numeric IDs and anything else never address a payment page. */
export function parsePaymentUuid(value: unknown): string | null {
  return typeof value === "string" && PAYMENT_UUID.test(value) ? value.toLowerCase() : null;
}

export function paymentPagePath(paymentUuid: string): string {
  return `/pay/${paymentUuid}`;
}

const CHECKABLE_PAYMENT_PROVIDERS = new Set(["heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"]);

export function isPaymentStatusCheckSupported(provider: string): boolean {
  return CHECKABLE_PAYMENT_PROVIDERS.has(provider);
}

/** Page link for a history row: only non-refunded provider payments with a valid row UUID. */
export function historyPaymentUuid(item: { uuid?: unknown; payment_id?: unknown; status?: unknown }): string | null {
  if (item.status === "refunded") return null;
  return item.payment_id === null || item.payment_id === undefined ? null : parsePaymentUuid(item.uuid);
}
