import type { AdminPaymentMethodKey, AdminPaymentMethodProvider } from "@/lib/api";

export interface AdminPaymentMethodDefinition {
  key: AdminPaymentMethodKey;
  label: string;
  providers: readonly AdminPaymentMethodProvider[];
}

export const ADMIN_PAYMENT_METHOD_DEFINITIONS: readonly AdminPaymentMethodDefinition[] = [
  { key: "sbp", label: "SBP", providers: ["platega", "moxin", "cispay", "rollypay"] },
  { key: "card_mir", label: "CARD MIR", providers: ["platega", "cispay"] },
  { key: "crypto", label: "CRYPTO", providers: ["heleket", "platega", "moxin", "2328pay", "cispay"] },
  { key: "stars", label: "STARS", providers: ["stars"] },
];

export function paymentMethodDefinition(key: string): AdminPaymentMethodDefinition | undefined {
  return ADMIN_PAYMENT_METHOD_DEFINITIONS.find((definition) => definition.key === key);
}
