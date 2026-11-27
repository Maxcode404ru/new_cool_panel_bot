import "server-only";
import type { AdminPlanInput, AdminPlanType, AdminPlanPeriod, AdminPlanLocationCategoryInput, TrafficResetMode } from "@/lib/api";

const PLAN_TYPES: AdminPlanType[] = ["trial", "periodic", "daily"];
const TRAFFIC_RESET_MODES: TrafficResetMode[] = ["global_monthly", "billing_cycle_monthly"];

function isValidPeriod(p: unknown): p is AdminPlanPeriod {
  if (typeof p !== "object" || p === null) return false;
  const period = p as Record<string, unknown>;
  return (
    typeof period.duration_days === "number" &&
    typeof period.price === "string" &&
    (period.id === undefined || typeof period.id === "number")
  );
}

function isValidLocationCategories(value: unknown): value is AdminPlanLocationCategoryInput[] {
  if (!Array.isArray(value) || value.length > 32) return false;
  let totalLocations = 0;

  return value.every((item) => {
    if (typeof item !== "object" || item === null) return false;
    const category = item as Record<string, unknown>;
    if (
      typeof category.name !== "string" ||
      category.name.trim().length === 0 ||
      category.name.length > 64 ||
      !Array.isArray(category.locations)
    ) return false;

    totalLocations += category.locations.length;
    if (totalLocations > 512) return false;

    return category.locations.every((item) => {
      if (typeof item !== "object" || item === null) return false;
      const location = item as Record<string, unknown>;
      return (
        (location.id === undefined || (typeof location.id === "number" && Number.isSafeInteger(location.id) && location.id > 0)) &&
        typeof location.name === "string" &&
        location.name.trim().length > 0 &&
        location.name.length <= 128 &&
        (location.icon_source_url === undefined || location.icon_source_url === null ||
          (typeof location.icon_source_url === "string" && location.icon_source_url.length <= 2048 && /^https:\/\//i.test(location.icon_source_url)))
      );
    });
  });
}

export function isValidAdminPlanInput(body: unknown, partial: boolean): body is Partial<AdminPlanInput> {
  if (typeof body !== "object" || body === null) return false;
  const b = body as Record<string, unknown>;

  const has = (key: string) => Object.prototype.hasOwnProperty.call(b, key);
  const required = (key: string, ok: boolean) => (partial ? !has(key) || ok : has(key) && ok);
  const optional = (key: string, ok: boolean) => !has(key) || ok;

  return (
    required("plan_type", PLAN_TYPES.includes(b.plan_type as AdminPlanType)) &&
    required("name_ru", typeof b.name_ru === "string") &&
    required("name_en", typeof b.name_en === "string") &&
    optional("icon_source_url", b.icon_source_url === null ||
      (typeof b.icon_source_url === "string" && b.icon_source_url.length <= 2048 && /^https:\/\//i.test(b.icon_source_url))) &&
    required("is_active", typeof b.is_active === "boolean") &&
    required("sort_order", typeof b.sort_order === "number") &&
    optional("traffic_limit_bytes", b.traffic_limit_bytes === null || typeof b.traffic_limit_bytes === "number") &&
    required("device_limit_default", typeof b.device_limit_default === "number") &&
    optional("device_limit_max", b.device_limit_max === null || typeof b.device_limit_max === "number") &&
    optional(
      "device_addon_price_per_30_days",
      b.device_addon_price_per_30_days === null || typeof b.device_addon_price_per_30_days === "string"
    ) &&
    optional("traffic_addon_enabled", typeof b.traffic_addon_enabled === "boolean") &&
    optional(
      "traffic_addon_price_per_gb",
      b.traffic_addon_price_per_gb === null || typeof b.traffic_addon_price_per_gb === "string"
    ) &&
    optional(
      "traffic_reset_mode",
      b.traffic_reset_mode === null || TRAFFIC_RESET_MODES.includes(b.traffic_reset_mode as TrafficResetMode)
    ) &&
    optional("daily_price", b.daily_price === null || typeof b.daily_price === "string") &&
    optional("trial_days", b.trial_days === null || typeof b.trial_days === "number") &&
    optional("trial_carry_over_enabled", b.trial_carry_over_enabled === null || typeof b.trial_carry_over_enabled === "boolean") &&
    required("squad_ids", Array.isArray(b.squad_ids) && b.squad_ids.every((s) => typeof s === "string")) &&
    required("periods", Array.isArray(b.periods) && b.periods.every(isValidPeriod)) &&
    required("location_categories", isValidLocationCategories(b.location_categories))
  );
}
