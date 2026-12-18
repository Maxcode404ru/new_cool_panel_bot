import { backendFetch, BackendError, readErrorDetailUnknown } from "./client";
import { BACKEND_UPLOAD_TIMEOUT_MS } from "./backend-request";

export type AdminPlanType = "trial" | "periodic" | "daily";
export type TrafficResetMode = "global_monthly" | "billing_cycle_monthly";

export interface AdminPlanPeriod {
  id?: number;
  duration_days: number;
  price: string;
}

export interface AdminPlanLocation {
  id: number;
  name: string;
  icon_source_url: string | null;
  icon_revision: number | null;
}

export interface AdminPlanLocationCategory {
  name: string;
  locations: AdminPlanLocation[];
}

export interface AdminPlanLocationInput {
  id?: number;
  name: string;
  icon_source_url?: string | null;
  icon_revision?: number | null;
}

export interface AdminPlanLocationCategoryInput {
  name: string;
  locations: AdminPlanLocationInput[];
}

export interface AdminSquad {
  id: string;
  name: string;
  sort_order?: number;
}

export interface AdminPlan {
  id: number;
  plan_type: AdminPlanType;
  name_ru: string;
  name_en: string;
  // The backend persists a normalized copy and periodically refreshes it.
  icon_source_url: string | null;
  icon_revision: number | null;
  is_active: boolean;
  sort_order: number;
  traffic_limit_bytes: number | null;
  device_limit_default: number;
  device_limit_max: number | null;
  device_addon_price_per_30_days: string | null;
  traffic_addon_enabled: boolean;
  traffic_addon_price_per_gb: string | null;
  traffic_reset_mode: TrafficResetMode | null;
  daily_price: string | null;
  trial_days: number | null;
  trial_carry_over_enabled: boolean | null;
  squad_ids: string[];
  periods: AdminPlanPeriod[];
  // Empty = visible/purchasable by every privilege (default).
  is_archived: boolean;
  privilege_ids: number[];
  location_categories?: AdminPlanLocationCategory[];
}

export type AdminPlanInput = Omit<AdminPlan, "id" | "icon_revision" | "icon_source_url" | "location_categories"> & {
  icon_source_url?: string | null;
};

// GET /admin/squads (AdminAuth)
export async function fetchAdminSquads(token: string): Promise<AdminSquad[]> {
  // The list carries administrator-controlled ordering and must stay fresh.
  const res = await backendFetch("/admin/squads", { method: "GET", token, cache: "no-store" });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin squads");
  }
  return res.json();
}

// GET /admin/plans (AdminAuth)
export async function fetchAdminPlans(token: string): Promise<AdminPlan[]> {
  const res = await backendFetch("/admin/plans", { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin plans");
  }
  return res.json();
}

// GET /admin/plans/{id} (AdminAuth)
export async function fetchAdminPlan(token: string, id: number): Promise<AdminPlan> {
  const res = await backendFetch(`/admin/plans/${id}`, { method: "GET", token });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch admin plan");
  }
  return res.json();
}

// POST /admin/plans (AdminAuth)
export async function createAdminPlan(token: string, input: AdminPlanInput): Promise<AdminPlan> {
  const res = await backendFetch("/admin/plans", {
    method: "POST",
    timeoutMs: typeof input.icon_source_url === "string" ? BACKEND_UPLOAD_TIMEOUT_MS : undefined,
    token,
    body: JSON.stringify({ ...input, location_categories: undefined, white_lists_enabled: false }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create admin plan", await readErrorDetailUnknown(res));
  }
  return res.json();
}

// PATCH /admin/plans/{id} (AdminAuth)
export async function updateAdminPlan(
  token: string,
  id: number,
  input: Partial<AdminPlanInput>
): Promise<AdminPlan> {
  const res = await backendFetch(`/admin/plans/${id}`, {
    method: "PATCH",
    timeoutMs: typeof input.icon_source_url === "string" ? BACKEND_UPLOAD_TIMEOUT_MS : undefined,
    token,
    body: JSON.stringify({ ...input, location_categories: undefined }),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to update admin plan", await readErrorDetailUnknown(res));
  }
  return res.json();
}
