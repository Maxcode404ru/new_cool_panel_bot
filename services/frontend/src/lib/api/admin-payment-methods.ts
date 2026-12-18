import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";

export interface AdminPaymentMethodOption {
  id: number;
  option_key: string;
  display_name: string;
  enabled: boolean;
  /** Legacy read-only field; current backends report 0. */
  min_amount_rub?: number;
  markup_percent: string;
}

export type PaymentMethodScope = "site" | "bot" | "both";
export type AdminPaymentMethodProvider = "heleket" | "platega" | "moxin" | "2328pay" | "cispay" | "anore" | "rollypay" | "stars";
export type AdminPaymentMethodKey = "sbp" | "card_mir" | "yoomoney" | "crypto" | "stars";

export interface AdminPaymentMethod {
  id: number;
  provider: AdminPaymentMethodProvider;
  method_key: AdminPaymentMethodKey;
  display_name_ru: string;
  display_name_en: string;
  enabled: boolean;
  scope: PaymentMethodScope;
  priority: number;
  delete_supported?: boolean;
  /** Legacy read-only field; current backends report 0. */
  min_amount_rub?: number;
  markup_percent: string;
  rate_to_rub: number | string | null;
  options: AdminPaymentMethodOption[];
}

export interface AdminPaymentMethodCreateInput {
  provider: AdminPaymentMethodProvider;
  method_key: AdminPaymentMethodKey;
  /** Legacy optional field, defaulted to 0 by the backend when omitted. */
  min_amount_rub?: number;
  markup_percent: number;
  enabled?: boolean;
  scope?: PaymentMethodScope;
  display_name_ru?: string;
  display_name_en?: string;
  rate_to_rub?: number | null;
}

export interface AdminPaymentMethodUpdateInput {
  enabled?: boolean;
  scope?: PaymentMethodScope;
  priority?: number;
  min_amount_rub?: number;
  markup_percent?: number;
  rate_to_rub?: number | null;
  provider?: AdminPaymentMethodProvider;
  display_name_ru?: string;
  display_name_en?: string;
}

export interface AdminPaymentMethodOptionUpdateInput {
  enabled?: boolean;
  min_amount_rub?: number;
  markup_percent?: number;
  display_name?: string;
}

export interface AdminPaymentMethodOrderInput {
  method_ids: number[];
}

// GET /admin/payment-methods (AdminAuth) — every row (any scope/enabled
// state), options eager-loaded, priority-ordered.
export async function fetchAdminPaymentMethods(token: string): Promise<AdminPaymentMethod[]> {
  const res = await backendFetch("/admin/payment-methods", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin payment methods", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function createAdminPaymentMethod(
  token: string,
  input: AdminPaymentMethodCreateInput,
): Promise<AdminPaymentMethod> {
  const res = await backendFetch("/admin/payment-methods", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create admin payment method", await readErrorDetailUnknown(res));
  }
  return res.json();
}

// PATCH /admin/payment-methods/{id} (AdminAuth) — provider can change only
// within the supported provider/method pairs; the remaining fields are partial.
export async function updateAdminPaymentMethod(
  token: string,
  id: number,
  input: AdminPaymentMethodUpdateInput
): Promise<AdminPaymentMethod> {
  const res = await backendFetch(`/admin/payment-methods/${id}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to update admin payment method", detail);
  }
  return res.json();
}

export async function deleteAdminPaymentMethod(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/payment-methods/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to delete admin payment method", await readErrorDetailUnknown(res));
  }
}

export async function reorderAdminPaymentMethods(
  token: string,
  input: AdminPaymentMethodOrderInput,
): Promise<AdminPaymentMethod[]> {
  const res = await backendFetch("/admin/payment-methods/order", {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to reorder admin payment methods", await readErrorDetailUnknown(res));
  }
  return res.json();
}

export async function updateAdminPaymentMethodOption(
  token: string,
  id: number,
  optionId: number,
  input: AdminPaymentMethodOptionUpdateInput
): Promise<AdminPaymentMethodOption> {
  const res = await backendFetch(`/admin/payment-methods/${id}/options/${optionId}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to update admin payment method option", detail);
  }
  return res.json();
}
