export const PAYMENT_PROVIDERS = ["heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"] as const;
export type PaymentProvider = (typeof PAYMENT_PROVIDERS)[number];

export function isPaymentProvider(value: unknown): value is PaymentProvider {
  return typeof value === "string" && (PAYMENT_PROVIDERS as readonly string[]).includes(value);
}
