export const TELEGRAM_COMMUNITY_PROMO_CODE = "TELEGRAM_COMMUNITY";

export interface CommunityOfferEligibility {
  enabled: boolean;
  is_member: boolean | null;
  discount_percent: number | null;
  plan_ids: number[];
  benefits?: { discount_enabled: boolean } | null;
}

export function communityDiscountPercentForPlan(
  offer: CommunityOfferEligibility | null,
  planId: number,
  telegramId: number | null,
): number | null {
  return telegramId != null && offer?.enabled && offer.benefits?.discount_enabled !== false && offer.is_member === true &&
    offer.discount_percent !== null && Number.isInteger(offer.discount_percent) &&
    offer.discount_percent >= 1 && offer.discount_percent <= 100 &&
    offer.plan_ids.includes(planId)
    ? offer.discount_percent
    : null;
}

export type CommunityFreePlanState = "offer" | "available" | "claimed" | "not_eligible";

export interface CommunityFreePlanOffer {
  enabled: boolean;
  benefits?: { free_subscription?: { duration_days: number } | null } | null;
  free_subscription_claim_status?: "available" | "claimed" | "not_eligible" | null;
}

export function communityFreePlanNotice(
  offer: CommunityFreePlanOffer | null,
  telegramId: number | null,
): { state: CommunityFreePlanState; days: number } | null {
  if (telegramId == null) return null;
  const days = offer?.enabled ? offer.benefits?.free_subscription?.duration_days : undefined;
  if (typeof days !== "number" || !Number.isInteger(days) || days < 1) return null;
  const claim = offer?.free_subscription_claim_status;
  if (claim === "available" || claim === "claimed" || claim === "not_eligible") return { state: claim, days };
  return { state: "offer", days };
}
