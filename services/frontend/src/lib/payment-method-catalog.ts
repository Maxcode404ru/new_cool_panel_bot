import type { AdminPaymentMethodKey, AdminPaymentMethodProvider } from "@/lib/api";

export interface AdminPaymentMethodDefinition {
  key: AdminPaymentMethodKey;
  label: string;
  providers: readonly AdminPaymentMethodProvider[];
}

export const ADMIN_PAYMENT_METHOD_DEFINITIONS: readonly AdminPaymentMethodDefinition[] = [
  { key: "sbp", label: "SBP", providers: ["platega", "moxin", "cispay", "anore", "rollypay"] },
  { key: "card_mir", label: "CARD MIR", providers: ["platega", "cispay", "anore", "rollypay"] },
  { key: "yoomoney", label: "YOOMONEY", providers: ["anore"] },
  { key: "crypto", label: "CRYPTO", providers: ["heleket", "platega", "moxin", "2328pay", "cispay", "anore", "rollypay"] },
  { key: "stars", label: "STARS", providers: ["stars"] },
];

export function paymentMethodDefinition(key: string): AdminPaymentMethodDefinition | undefined {
  return ADMIN_PAYMENT_METHOD_DEFINITIONS.find((definition) => definition.key === key);
}
