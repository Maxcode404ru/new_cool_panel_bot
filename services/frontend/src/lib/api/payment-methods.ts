import { backendFetch, BackendError } from "./client";
import {
  filterPaymentMethodsForScenario,
  sanitizePaymentMethodCatalog,
} from "../payment-dispatch";

export interface PublicPaymentMethodOption {
  option_key: string;
  display_name: string;
  /** Legacy read-only field; current backends report 0. */
  min_amount_rub?: number;
}

export interface PublicPaymentMethod {
  provider: "heleket" | "platega" | "moxin" | "2328pay" | "cispay" | "anore" | "rollypay" | "stars";
  method_key: string;
  /** Canonical fallback label supplied by the backend for every locale. */
  display_name: string;
  /** Admin-configured name shown for the RU/EN interface locale. */
  display_name_ru: string;
  display_name_en: string;
  /** Legacy read-only field; current backends report 0. */
  min_amount_rub?: number;
  markup_percent: string;
  priority: number;
  options: PublicPaymentMethodOption[];
}

async function readPaymentMethods(res: Response): Promise<unknown> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

export async function fetchBalancePaymentMethods(token: string): Promise<PublicPaymentMethod[]> {
  const res = await backendFetch("/me/balance/payment-methods", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch available payment methods");
  }
  return sanitizePaymentMethodCatalog(await readPaymentMethods(res));
}

/**
 * Public site-scope method list for marketing pages. Backend
 * `GET /api/payment-methods` is the stable unauthenticated alias of the cabinet
 * balance route and needs no session.
 */
export async function fetchPublicPaymentMethods(): Promise<PublicPaymentMethod[]> {
  const res = await backendFetch("/payment-methods", { method: "GET" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch public payment methods");
  }
  return filterPaymentMethodsForScenario(await readPaymentMethods(res), "public");
}
