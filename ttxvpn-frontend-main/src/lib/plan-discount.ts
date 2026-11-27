import { communityDiscountPercentForPlan, type CommunityOfferEligibility } from "./promo-offer.ts";

export interface DiscountedPlanPeriod {
  id: number;
  discount_percent?: number | null;
}

export interface DiscountedPlan {
  id: number;
  discount_percent?: number | null;
  periods: DiscountedPlanPeriod[];
}

function validDiscountPercent(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 100 ? value : null;
}

export function effectivePlanDiscountPercent(
  plan: DiscountedPlan,
  periodId: number | null,
  communityOffer: CommunityOfferEligibility | null,
  telegramId: number | null,
): number | null {
  if (plan.discount_percent === undefined) {
    return communityDiscountPercentForPlan(communityOffer, plan.id, telegramId);
  }

  const periods = periodId === null ? plan.periods : plan.periods.filter((period) => period.id === periodId);
  const candidates = periods.length > 0
    ? periods.map((period) => period.discount_percent === undefined ? plan.discount_percent : period.discount_percent)
    : [plan.discount_percent];

  return candidates.reduce<number | null>((best, value) => {
    const percent = validDiscountPercent(value);
    return percent !== null && (best === null || percent > best) ? percent : best;
  }, null);
}
