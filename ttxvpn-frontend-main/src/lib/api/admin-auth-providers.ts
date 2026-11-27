import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";

// Telegram is deliberately excluded — it has no admin-configurable
// credentials (see README "Внешняя авторизация").
export const MANAGEABLE_AUTH_PROVIDERS = ["google", "yandex", "discord", "github"] as const;
export type ManageableAuthProvider = (typeof MANAGEABLE_AUTH_PROVIDERS)[number];

export type AuthProviderSource = "env" | "database" | "unconfigured";
export type AdminProviderStatus = "active" | "inactive" | "error";
export type AdminProviderStatusError =
  | "provider_unavailable"
  | "provider_credentials_invalid"
  | "encryption_key_missing"
  | "encryption_key_invalid";

export interface AdminProviderOut {
  provider: string;
  source: AuthProviderSource;
  enabled: boolean;
  client_id: string | null;
  client_secret_configured: boolean;
  sole_login_users_count: number;
  status?: AdminProviderStatus;
  status_error?: AdminProviderStatusError | null;
}

// GET /admin/auth-providers (AdminAuth)
export async function fetchAdminAuthProviders(token: string): Promise<AdminProviderOut[]> {
  const res = await backendFetch("/admin/auth-providers", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin auth providers", await readErrorDetailUnknown(res));
  }
  return stripWriteOnlyFields(await res.json()) as AdminProviderOut[];
}

export interface AdminProviderUpdateInput {
  enabled?: boolean;
  client_id?: string;
  client_secret?: string;
  confirm?: boolean;
}

export async function updateAdminAuthProvider(
  token: string,
  provider: string,
  input: AdminProviderUpdateInput
): Promise<AdminProviderOut> {
  const res = await backendFetch(`/admin/auth-providers/${provider}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to update admin auth provider", detail);
  }
  return stripWriteOnlyFields(await res.json()) as AdminProviderOut;
}

export interface SoleLoginLockoutDetail {
  code: "sole_login_lockout_confirmation_required";
  sole_login_users_count: number;
}

export function isSoleLoginLockoutDetail(detail: unknown): detail is SoleLoginLockoutDetail {
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { code?: unknown }).code === "sole_login_lockout_confirmation_required"
  );
}
