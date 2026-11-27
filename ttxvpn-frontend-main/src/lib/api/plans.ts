import { backendFetch, BackendError } from "./client";
import type { Locale } from "@/lib/i18n";

export interface CabinetPlanPeriod {
  id: number;
  duration_days: number;
  price: string;
  discount_percent?: number | null;
}

export type PlanTrafficResetMode = "global_monthly" | "billing_cycle_monthly";

export interface CabinetPlanLocation {
  id: number;
  name: string;
  icon_revision: number | null;
}

export interface CabinetPlanLocationCategory {
  name: string;
  locations: CabinetPlanLocation[];
}

export interface CabinetPlan {
  id: number;
  name: string;
  display_name?: string | null;
  short_name: string;
  icon_revision?: number | null;
  price: string;
  discount_percent?: number | null;
  duration_days: number;
  traffic_limit_bytes: number | null;
  // Additive backend field; optional until the corresponding contract is deployed.
  traffic_reset_mode?: PlanTrafficResetMode | null;
  device_limit: number;
  device_limit_max: number | null;
  plan_type: "trial" | "periodic" | "daily";
  periods: CabinetPlanPeriod[];
  location_categories?: CabinetPlanLocationCategory[] | null;
}

// GET /plans (public catalog or CabinetAuth)
export async function fetchPlans(token: string | null, lang: Locale): Promise<CabinetPlan[]> {
  const res = await backendFetch(`/plans?lang=${lang}`, {
    method: "GET",
    ...(token ? { token } : {}),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch plans");
  }
  return res.json();
}
