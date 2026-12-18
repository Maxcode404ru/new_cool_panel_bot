import type { CabinetPlan } from "./api/plans";
import type { CabinetSubscription } from "./api/subscription";
import { maxAddonQuantity } from "./subscription-checkout.ts";

export interface RenewalSelection {
  plan: CabinetPlan | null;
  periodId: number | null;
  carriedAddonQuantity: number;
}

export type PersonalPlanCatalog =
  | { status: "ready"; plans: CabinetPlan[] }
  | { status: "failed" };

export interface RenewalCatalogSelection extends RenewalSelection {
  renewalPlan: CabinetPlan | null;
  renewalPlanUnavailable: boolean;
  catalogFailed: boolean;
}

export function carriedAddonQuantityForPlan(
  subscription: CabinetSubscription | null,
  plan: CabinetPlan,
): number {
  if (!subscription || subscription.subscription_status !== "active") return 0;

  const samePlan = subscription.current_plan_id != null
    ? subscription.current_plan_id === plan.id
    : subscription.current_plan_name === plan.name;
  const quantity = samePlan
    ? subscription.device_addon_pending_count ?? subscription.device_addon_count
    : subscription.device_addon_count;
  const normalized = Number.isFinite(quantity) ? Math.max(0, Math.floor(quantity)) : 0;

  return samePlan && plan.device_limit_max !== null
    ? Math.min(normalized, maxAddonQuantity(plan))
    : normalized;
}

/** Resolve the safest available preselection for a renewal flow. */
export function resolveRenewalSelection(
  subscription: CabinetSubscription | null,
  plans: CabinetPlan[],
): RenewalSelection {
  if (!subscription) return { plan: null, periodId: null, carriedAddonQuantity: 0 };

  const plan =
    (subscription.current_plan_id != null
      ? plans.find((candidate) => candidate.id === subscription.current_plan_id)
      : undefined) ??
    (subscription.current_plan_name
      ? plans.find((candidate) => candidate.name === subscription.current_plan_name)
      : undefined) ??
    null;

  if (!plan) return { plan: null, periodId: null, carriedAddonQuantity: 0 };

  const period =
    (subscription.current_plan_period_id != null
      ? plan.periods.find((candidate) => candidate.id === subscription.current_plan_period_id)
      : undefined) ??
    (subscription.renewal_duration_days != null
      ? plan.periods.find((candidate) => candidate.duration_days === subscription.renewal_duration_days)
      : undefined) ??
    plan.periods[0] ??
    null;

  return {
    plan,
    periodId: period?.id ?? null,
    carriedAddonQuantity: carriedAddonQuantityForPlan(subscription, plan),
  };
}

/** Separate a successful personal catalog from a failed load. */
export function resolveRenewalCatalog(
  subscription: CabinetSubscription | null,
  catalog: PersonalPlanCatalog,
): RenewalCatalogSelection {
  if (catalog.status === "failed") {
    return {
      plan: null,
      periodId: null,
      carriedAddonQuantity: 0,
      renewalPlan: null,
      renewalPlanUnavailable: false,
      catalogFailed: true,
    };
  }

  const renewal = resolveRenewalSelection(subscription, catalog.plans);
  const renewalPlan =
    renewal.plan && renewal.plan.plan_type === "periodic" && renewal.plan.periods.length > 0
      ? renewal.plan
      : null;

  return {
    ...renewal,
    renewalPlan,
    renewalPlanUnavailable: renewal.plan === null,
    catalogFailed: false,
  };
}
