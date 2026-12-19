import type { CabinetPlan } from "@/lib/api";

type PlanVisibilityFields = Pick<CabinetPlan, "is_public" | "is_archived" | "privilege_ids">;

/**
 * Public catalog guard. Older backends do not send visibility fields; in that
 * case the backend's own public catalog filter remains authoritative.
 */
export function isPublicCatalogPlan(plan: PlanVisibilityFields): boolean {
  if (plan.is_public === false) return false;
  if (plan.is_archived === true) return false;
  if (Array.isArray(plan.privilege_ids) && plan.privilege_ids.length > 0) return false;
  return true;
}

export function filterPublicCatalogPlans<T extends PlanVisibilityFields>(plans: T[]): T[] {
  return plans.filter(isPublicCatalogPlan);
}

/** Gift checkout is limited to plans the public catalog exposes. */
export function isGiftablePlan(plan: PlanVisibilityFields): boolean {
  return isPublicCatalogPlan(plan);
}
