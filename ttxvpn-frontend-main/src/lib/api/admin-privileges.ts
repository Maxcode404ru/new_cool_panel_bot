import { backendFetch, readErrorDetail, BackendError } from "./client";

export interface AdminPrivilegePlanDiscount {
  plan_id: number;
  discount_percent: number;
  // Empty = discount applies to every period of that plan.
  period_ids: number[];
}

export interface AdminPrivilege {
  id: number;
  name: string;
  is_default: boolean;
  auto_assign_min_topup: string | null;
  sort_order: number;
  user_count: number;
  plan_discounts: AdminPrivilegePlanDiscount[];
}

export type AdminPrivilegeInput = Omit<AdminPrivilege, "id" | "is_default" | "user_count">;

// GET /admin/privileges (AdminAuth)
export async function fetchAdminPrivileges(token: string): Promise<AdminPrivilege[]> {
  const res = await backendFetch("/admin/privileges", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin privileges");
  }
  return res.json();
}

// GET /admin/privileges/{id} (AdminAuth)
export async function fetchAdminPrivilege(token: string, id: number): Promise<AdminPrivilege> {
  const res = await backendFetch(`/admin/privileges/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin privilege");
  }
  return res.json();
}

// POST /admin/privileges (AdminAuth)
export async function createAdminPrivilege(token: string, input: AdminPrivilegeInput): Promise<AdminPrivilege> {
  const res = await backendFetch("/admin/privileges", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create admin privilege");
  }
  return res.json();
}

// PATCH /admin/privileges/{id} (AdminAuth)
export async function updateAdminPrivilege(
  token: string,
  id: number,
  input: Partial<AdminPrivilegeInput>
): Promise<AdminPrivilege> {
  const res = await backendFetch(`/admin/privileges/${id}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update admin privilege");
  }
  return res.json();
}

export async function deleteAdminPrivilege(token: string, id: number): Promise<void> {
  const res = await backendFetch(`/admin/privileges/${id}`, { method: "DELETE", token });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to delete admin privilege", detail);
  }
}
