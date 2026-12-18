export const ADMIN_PAYMENT_PROVIDERS = ["heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay", "stars"] as const;
export type AdminPaymentProviderName = (typeof ADMIN_PAYMENT_PROVIDERS)[number];

export function isAdminPaymentProvider(value: unknown): value is AdminPaymentProviderName {
  return typeof value === "string" && (ADMIN_PAYMENT_PROVIDERS as readonly string[]).includes(value);
}
