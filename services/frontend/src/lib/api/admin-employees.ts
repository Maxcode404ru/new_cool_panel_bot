import { backendFetch, BackendError, readErrorDetailUnknown } from "./client";
import type {
  AdminEmployee,
  AdminEmployeeCreateInput,
  AdminEmployeeUpdateInput,
  EmployeeRolesCatalog,
} from "@/lib/admin-employees";

export type {
  AdminEmployee,
  AdminEmployeeCreateInput,
  AdminEmployeeUpdateInput,
  EmployeeRolePreset,
  EmployeeRolesCatalog,
} from "@/lib/admin-employees";

async function throwResponseError(res: Response, message: string): Promise<never> {
  throw new BackendError(res.status, message, await readErrorDetailUnknown(res));
}

// GET /admin/employees (AdminAuth, `admin.employees`)
export async function fetchAdminEmployees(token: string): Promise<AdminEmployee[]> {
  const res = await backendFetch("/admin/employees", { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch admin employees");
  return res.json();
}

// GET /admin/employees/roles (AdminAuth, `admin.employees`); authoritative
// role presets and permission catalog.
export async function fetchAdminEmployeeRoles(token: string): Promise<EmployeeRolesCatalog> {
  const res = await backendFetch("/admin/employees/roles", { method: "GET", token });
  if (!res.ok) return throwResponseError(res, "Failed to fetch admin employee roles");
  return res.json();
}

// POST /admin/employees (AdminAuth, `admin.employees.manage`)
export async function createAdminEmployee(
  token: string,
  input: AdminEmployeeCreateInput,
): Promise<AdminEmployee> {
  const res = await backendFetch("/admin/employees", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) return throwResponseError(res, "Failed to create admin employee");
  return res.json();
}

// PATCH /admin/employees/{user_id} (AdminAuth, `admin.employees.manage`)
export async function updateAdminEmployee(
  token: string,
  userId: number,
  input: AdminEmployeeUpdateInput,
): Promise<AdminEmployee> {
  const res = await backendFetch(`/admin/employees/${userId}`, {
    method: "PATCH",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) return throwResponseError(res, "Failed to update admin employee");
  return res.json();
}

// DELETE /admin/employees/{user_id} (AdminAuth, `admin.employees.manage`)
export async function deleteAdminEmployee(token: string, userId: number): Promise<{ ok: boolean }> {
  const res = await backendFetch(`/admin/employees/${userId}`, { method: "DELETE", token });
  if (!res.ok) return throwResponseError(res, "Failed to delete admin employee");
  return res.json();
}
