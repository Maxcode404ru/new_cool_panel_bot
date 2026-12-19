import { backendFetch, readErrorDetail, BackendError } from "./client";
import { filterPublicCatalogPlans } from "@/lib/plan-visibility";
import type { Locale } from "@/lib/i18n";

export interface CabinetPlanPeriod {
  id: number;
  duration_days: number;
  price: string;
  discount_percent?: number | null;
}

export type PlanTrafficResetMode = "global_monthly" | "billing_cycle_monthly";

export interface SquadPlanLocation {
  id: number;
  name: string;
  country_code: string;
  flag_url: string;
  flag_emoji: string;
}

export interface SquadLocationGroup {
  squad_id: string;
  name: string;
  locations: SquadPlanLocation[];
}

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
  description?: string | null;
  discount_percent?: number | null;
  duration_days: number;
  traffic_limit_bytes: number | null;
  // Additive backend field; optional until the corresponding contract is deployed.
  traffic_reset_mode?: PlanTrafficResetMode | null;
  device_limit: number;
  device_limit_max: number | null;
  plan_type: "trial" | "periodic" | "daily";
  periods: CabinetPlanPeriod[];
  locations?: SquadPlanLocation[] | null;
  location_groups?: SquadLocationGroup[] | null;
  location_categories?: CabinetPlanLocationCategory[] | null;
  /** Additive public-catalog visibility metadata; absent on older backends. */
  is_public?: boolean | null;
  is_archived?: boolean | null;
  privilege_ids?: number[] | null;
}

// GET /plans (public catalog or CabinetAuth)
export async function fetchPlans(token: string | null, lang: Locale): Promise<CabinetPlan[]> {
  const res = await backendFetch(`/plans?lang=${lang}`, {
    method: "GET",
    ...(token ? { token } : {}),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch plans", await readErrorDetail(res));
  }
  return res.json();
}

/** Public catalog stays fresh when squad locations change. */
export async function fetchPublicPlans(lang: Locale): Promise<CabinetPlan[]> {
  const internalKey = process.env.INTERNAL_API_KEY?.trim();
  const res = await backendFetch(`/plans?lang=${lang}`, {
    method: "GET",
    // The backend catalog endpoint is internal-or-cabinet; the public page
    // reads the catalog server-side, so use the internal server credential
    // and never expose it to browser code.
    ...(internalKey ? { headers: { "X-Internal-Key": internalKey } } : {}),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch public plans");
  }
  const plans: CabinetPlan[] = await res.json();
  return filterPublicCatalogPlans(plans);
}
