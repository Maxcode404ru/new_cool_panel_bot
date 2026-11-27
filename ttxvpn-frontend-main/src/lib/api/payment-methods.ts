import { backendFetch, BackendError } from "./client";

export interface PublicPaymentMethodOption {
  option_key: string;
  display_name: string;
  min_amount_rub: number;
}

export interface PublicPaymentMethod {
  provider: "heleket" | "platega" | "moxin" | "2328pay" | "cispay" | "stars";
  method_key: string;
  /** Canonical fallback label supplied by the backend for every locale. */
  display_name: string;
  /** Admin-configured name shown for the RU/EN interface locale. */
  display_name_ru: string;
  display_name_en: string;
  min_amount_rub: number;
  markup_percent: string;
  priority: number;
  options: PublicPaymentMethodOption[];
}

export async function fetchBalancePaymentMethods(token: string): Promise<PublicPaymentMethod[]> {
  const res = await backendFetch("/me/balance/payment-methods", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch available payment methods");
  }
  return res.json();
}

