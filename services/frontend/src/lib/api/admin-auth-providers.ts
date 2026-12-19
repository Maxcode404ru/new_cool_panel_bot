import { backendFetch, readErrorDetailUnknown, BackendError } from "./client";
import { stripWriteOnlyFields } from "@/lib/write-only-fields";
import type { AdminProviderOut } from "@/lib/admin-auth-provider-settings";

export * from "@/lib/admin-auth-provider-settings";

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
