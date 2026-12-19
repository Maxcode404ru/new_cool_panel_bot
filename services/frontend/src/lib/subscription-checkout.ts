import type { CabinetPlan } from "@/lib/api";

const UNCAPPED_ADDON_LIMIT = 20;

type PlanPeriod = CabinetPlan["periods"][number];

export interface PeriodSavings {
  amount: number;
  percent: number;
}

export interface CheckoutDiscount {
  amount: number;
  percent: number;
}

function checkoutQuoteDiscount(
  discountAmount: string | undefined,
  discountPercent: number | null | undefined,
): CheckoutDiscount | null {
  if (discountAmount === undefined || discountPercent === undefined || discountPercent === null) return null;
  if (!Number.isInteger(discountPercent) || discountPercent < 1 || discountPercent > 100) return null;

  const amount = Number(discountAmount);
  if (!discountAmount.trim() || !Number.isFinite(amount) || amount <= 0) return null;

  return { amount, percent: discountPercent };
}

export function checkoutDiscount(
  basePrice: string | null | undefined,
  discountedPrice: string | number | null | undefined,
  percent: number | null,
): CheckoutDiscount | null {
  if (percent === null || !Number.isInteger(percent) || percent < 1 || percent > 100) return null;

  const base = typeof basePrice === "string" ? Number.parseFloat(basePrice) : Number.NaN;
  const discounted = typeof discountedPrice === "string" ? Number.parseFloat(discountedPrice) : discountedPrice;
  if (typeof discounted !== "number" || !Number.isFinite(base) || !Number.isFinite(discounted) || base <= 0 || discounted < 0) return null;

  const amount = Math.round((base - discounted) * 100) / 100;
  return amount >= 0.01 ? { amount, percent } : null;
}

export function quoteCheckoutDiscount(
  quote: {
    plan_price: string;
    discount_percent?: number | null;
    discount_amount?: string;
  },
  basePrice: string | null | undefined,
  fallbackPercent: number | null,
): CheckoutDiscount | null {
  if (quote.discount_amount !== undefined || quote.discount_percent !== undefined) {
    return checkoutQuoteDiscount(quote.discount_amount, quote.discount_percent);
  }

  return checkoutDiscount(basePrice, quote.plan_price, fallbackPercent);
}

export function maxAddonQuantity(plan: CabinetPlan, carriedAddonQuantity = 0): number {
  if (plan.device_limit_max === null) return UNCAPPED_ADDON_LIMIT;
  const carried = Number.isFinite(carriedAddonQuantity) ? Math.max(0, Math.floor(carriedAddonQuantity)) : 0;
  return Math.max(0, plan.device_limit_max - plan.device_limit - carried);
}

export function clampAddonQuantity(plan: CabinetPlan, quantity: number | undefined, carriedAddonQuantity = 0): number {
  const normalized = Number.isFinite(quantity) ? Math.floor(quantity as number) : 0;
  return Math.max(0, Math.min(maxAddonQuantity(plan, carriedAddonQuantity), normalized));
}

export function periodSavings(period: PlanPeriod, basePeriod: PlanPeriod | null): PeriodSavings | null {
  if (!basePeriod || period.id === basePeriod.id) return null;

  const baseDays = Number(basePeriod.duration_days);
  const periodDays = Number(period.duration_days);
  const basePrice = parseFloat(basePeriod.price);
  const price = parseFloat(period.price);

  if (!Number.isFinite(baseDays) || baseDays <= 0 || !Number.isFinite(periodDays) || periodDays <= 0) return null;
  if (!Number.isFinite(basePrice) || !Number.isFinite(price) || basePrice < 0 || price < 0) return null;

  const expectedPrice = (basePrice / baseDays) * periodDays;
  const amount = expectedPrice - price;
  if (amount < 0.01 || expectedPrice <= 0) return null;

  return { amount, percent: Math.round((amount / expectedPrice) * 100) };
}
