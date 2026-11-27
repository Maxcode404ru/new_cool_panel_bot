import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import { ADMIN_PAYMENT_PROVIDERS, isAdminPaymentProvider, type AdminPaymentProviderName } from "@/lib/admin-payment-provider-types";

export { ADMIN_PAYMENT_PROVIDERS, isAdminPaymentProvider };
export type { AdminPaymentProviderName };

export interface AdminPaymentProvider {
  provider: AdminPaymentProviderName;
  enabled?: boolean;
  webhook_path: string;
  merchant_id_configured: boolean;
  api_key_configured: boolean;
  public_key_configured: boolean;
  webhook_secret_configured: boolean;
  cash_key_configured: boolean;
  shop_id: number | null;
  payment_timeout_minutes: number | null;
  auth_mode: "account" | "cash" | null;
  ready: boolean | null;
  description_subscription_ru: string | null;
  description_subscription_en: string | null;
  description_topup_ru: string | null;
  description_topup_en: string | null;
  stars_to_rub_rate: number | null;
  updated_at: string | null;
}

export interface AdminPaymentProviderUpdateInput {
  enabled?: boolean;
  merchant_id?: string | null;
  api_key?: string | null;
  public_key?: string | null;
  webhook_secret?: string | null;
  cash_key?: string | null;
  shop_id?: number | null;
  payment_timeout_minutes?: number | null;
  webhook_path?: string;
  description_subscription_ru?: string;
  description_subscription_en?: string;
  description_topup_ru?: string;
  description_topup_en?: string;
  stars_to_rub_rate?: number;
}

export async function fetchAdminPaymentProviders(token: string): Promise<AdminPaymentProvider[]> {
  const res = await backendFetch("/admin/payment-providers", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin payment providers", await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminPaymentProvider[];
}

export async function fetchAdminPaymentProvider(
  token: string,
  provider: AdminPaymentProviderName,
): Promise<AdminPaymentProvider> {
  const res = await backendFetch(`/admin/payment-providers/${provider}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin payment provider", await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminPaymentProvider;
}

export async function updateAdminPaymentProvider(
  token: string,
  provider: AdminPaymentProviderName,
  input: AdminPaymentProviderUpdateInput,
): Promise<AdminPaymentProvider> {
  const res = await backendFetch(`/admin/payment-providers/${provider}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update admin payment provider", await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminPaymentProvider;
}
