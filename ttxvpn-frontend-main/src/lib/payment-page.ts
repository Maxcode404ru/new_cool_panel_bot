const PAYMENT_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Canonical lowercase payment UUID; numeric IDs and anything else never address a payment page. */
export function parsePaymentUuid(value: unknown): string | null {
  return typeof value === "string" && PAYMENT_UUID.test(value) ? value.toLowerCase() : null;
}

export function paymentPagePath(paymentUuid: string): string {
  return `/pay/${paymentUuid}`;
}

const CHECKABLE_PAYMENT_PROVIDERS = new Set(["heleket", "platega", "moxin", "2328pay", "cispay"]);

export function isPaymentStatusCheckSupported(provider: string): boolean {
  return CHECKABLE_PAYMENT_PROVIDERS.has(provider);
}

/** Page link for a history row: only provider payments (non-null `payment_id`) with a valid row UUID. */
export function historyPaymentUuid(item: { uuid?: unknown; payment_id?: unknown }): string | null {
  return item.payment_id === null || item.payment_id === undefined ? null : parsePaymentUuid(item.uuid);
}
