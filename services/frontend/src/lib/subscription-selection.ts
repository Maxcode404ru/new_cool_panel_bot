import type { CabinetPlan } from "./api/plans.ts";
import { parsePositiveIntegerId } from "./route-params.ts";

export interface SubscriptionPreselection {
  planId: number;
  periodId: number;
}

/** Identifier-only internal path for the cabinet plan preselection. */
export function subscriptionManageSelectionPath(
  planId: number,
  periodId: number,
): string {
  const params = new URLSearchParams();
  params.set("plan_id", String(planId));
  params.set("period_id", String(periodId));
  return `/subscription/manage?${params.toString()}`;
}

/** Landing CTA destination: only plan/period IDs travel through the safe `next`. */
export function landingPlanLoginHref(
  plan: CabinetPlan,
  periodId: number | null,
): string | null {
  const selection = resolveSubscriptionPreselection(
    { plan_id: String(plan.id), period_id: periodId === null ? null : String(periodId) },
    [plan],
  );
  if (!selection) return null;
  const path = subscriptionManageSelectionPath(selection.planId, selection.periodId);
  return `/login?next=${encodeURIComponent(path)}`;
}

/**
 * Validate a landing preselection against the current personal cabinet catalog.
 * Invalid or incomplete parameters return null so the cabinet keeps its normal
 * catalog without substituting another plan or period.
 */
export function resolveSubscriptionPreselection(
  params: {
    plan_id?: string | string[] | null;
    period_id?: string | string[] | null;
  },
  plans: CabinetPlan[],
): SubscriptionPreselection | null {
  const rawPlanId = params.plan_id;
  const rawPeriodId = params.period_id;
  if (Array.isArray(rawPlanId) || Array.isArray(rawPeriodId)) return null;

  const planId = parsePositiveIntegerId(rawPlanId);
  const periodId = parsePositiveIntegerId(rawPeriodId);
  if (planId === null || periodId === null) return null;

  const plan = plans.find((candidate) => candidate.id === planId);
  if (!plan || plan.plan_type !== "periodic" || plan.periods.length === 0) return null;
  if (!plan.periods.some((period) => period.id === periodId)) return null;

  return { planId, periodId };
}
