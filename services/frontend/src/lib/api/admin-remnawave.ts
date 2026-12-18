import { backendFetch, readErrorDetail, BackendError } from "./client";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";

export interface AdminRemnawaveSettings {
  subscription_page_id: string;
  default_subscription_page_id: string;
  is_default: boolean;
  remnawave_url: string | null;
  api_key_configured: boolean;
}

export interface AdminRemnawaveSettingsUpdate {
  subscription_page_id?: string | null;
  remnawave_url?: string | null;
  api_key?: string;
}

export interface AdminRemnawaveSubscriptionPage {
  uuid: string;
  name: string;
  view_position: number;
}

// GET /admin/remnawave/settings (AdminAuth)
export async function fetchAdminRemnawaveSettings(token: string): Promise<AdminRemnawaveSettings> {
  const res = await backendFetch("/admin/remnawave/settings", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch Remnawave settings", await readErrorDetail(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminRemnawaveSettings;
}

// PATCH /admin/remnawave/settings (AdminAuth)
export async function updateAdminRemnawaveSettings(
  token: string,
  input: AdminRemnawaveSettingsUpdate,
): Promise<AdminRemnawaveSettings> {
  const res = await backendFetch("/admin/remnawave/settings", {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update Remnawave settings", await readErrorDetail(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminRemnawaveSettings;
}

// GET /admin/remnawave/subscription-pages (AdminAuth)
export async function fetchAdminRemnawaveSubscriptionPages(token: string): Promise<AdminRemnawaveSubscriptionPage[]> {
  const res = await backendFetch("/admin/remnawave/subscription-pages", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch Remnawave subscription pages", await readErrorDetail(res));
  }
  return res.json();
}
