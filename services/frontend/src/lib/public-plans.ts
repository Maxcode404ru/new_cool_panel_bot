import type { CabinetPlan, SquadPlanLocation } from "@/lib/api/plans";
import type { Locale } from "@/lib/i18n";

function parsePriceValue(value: string | number | null | undefined): number {
  const amount = typeof value === "string" ? Number.parseFloat(value) : value;
  return typeof amount === "number" && Number.isFinite(amount) && amount >= 0 ? amount : 0;
}

/** Lowest advertised price across a plan's selectable periods. */
export function planMinimumPrice(plan: CabinetPlan): number {
  const prices = plan.periods
    .map((period) => Number.parseFloat(period.price))
    .filter((price) => Number.isFinite(price) && price >= 0);
  if (prices.length > 0) return Math.min(...prices);
  const base = Number.parseFloat(plan.price);
  return Number.isFinite(base) && base >= 0 ? base : 0;
}

export interface PlanPriceOption {
  periodId: number | null;
  durationDays: number;
  price: number;
  discountPercent: number | null;
}

/** Selectable backend prices for a plan, falling back to its base price. */
export function planPriceOptions(plan: CabinetPlan): PlanPriceOption[] {
  if (Array.isArray(plan.periods) && plan.periods.length > 0) {
    return plan.periods
      .map((period) => ({
        periodId: period.id,
        durationDays: Math.max(0, Math.round(period.duration_days)),
        price: parsePriceValue(period.price),
        discountPercent: typeof period.discount_percent === "number" ? period.discount_percent : null,
      }))
      .sort((a, b) => a.durationDays - b.durationDays);
  }
  return [{
    periodId: null,
    durationDays: Math.max(0, Math.round(plan.duration_days)),
    price: parsePriceValue(plan.price),
    discountPercent: typeof plan.discount_percent === "number" ? plan.discount_percent : null,
  }];
}

/** Sorted unique durations available across the public catalog. */
export function catalogPeriodDurations(plans: CabinetPlan[]): number[] {
  const durations = new Set<number>();
  for (const plan of plans) {
    for (const option of planPriceOptions(plan)) {
      if (option.durationDays > 0) durations.add(option.durationDays);
    }
  }
  return [...durations].sort((a, b) => a - b);
}

export function planPriceForDuration(plan: CabinetPlan, durationDays: number): PlanPriceOption | null {
  return planPriceOptions(plan).find((option) => option.durationDays === durationDays) ?? null;
}

/** Public ruble price without forced kopecks for whole amounts. */
export function formatPublicPrice(amount: number | string, lang: Locale): string {
  const value = parsePriceValue(amount);
  const formatted = new Intl.NumberFormat(lang === "ru" ? "ru-RU" : "en-US", {
    maximumFractionDigits: 2,
  }).format(value);
  return `${formatted} ₽`;
}

export interface PlanLocationEntry {
  name: string;
  countryCode: string | null;
}

function entryFromLocation(location: SquadPlanLocation): PlanLocationEntry | null {
  const name = location.name?.trim();
  if (!name) return null;
  const code = typeof location.country_code === "string" ? location.country_code.trim().toLowerCase() : "";
  return { name, countryCode: code || null };
}

export function planLocationEntries(plan: CabinetPlan): PlanLocationEntry[] {
  if (Array.isArray(plan.location_groups)) {
    return plan.location_groups.flatMap((group) =>
      group.locations.map(entryFromLocation).filter((entry): entry is PlanLocationEntry => entry !== null)
    );
  }
  if (Array.isArray(plan.locations)) {
    return plan.locations.map(entryFromLocation).filter((entry): entry is PlanLocationEntry => entry !== null);
  }
  if (!Array.isArray(plan.location_categories)) return [];
  return plan.location_categories.flatMap((category) =>
    Array.isArray(category.locations)
      ? category.locations
        .map((location) => location.name.trim())
        .filter(Boolean)
        .map((name) => ({ name, countryCode: null }))
      : []
  );
}

export function planLocationNames(plan: CabinetPlan): string[] {
  return planLocationEntries(plan).map((location) => location.name);
}

export function planLocationCount(plan: CabinetPlan): number {
  return planLocationNames(plan).length;
}

export interface PublicLocationSummary {
  name: string;
  planNames: string[];
}

/** Unique location names across the public catalog, with the plans that include them. */
export function aggregatePlanLocations(plans: CabinetPlan[]): PublicLocationSummary[] {
  const locations = new Map<string, Set<string>>();
  for (const plan of plans) {
    const planName = plan.display_name?.trim() || plan.name;
    for (const location of planLocationNames(plan)) {
      const plansForLocation = locations.get(location) ?? new Set<string>();
      plansForLocation.add(planName);
      locations.set(location, plansForLocation);
    }
  }
  return [...locations.entries()]
    .map(([name, planNames]) => ({ name, planNames: [...planNames].sort((a, b) => a.localeCompare(b)) }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Unique locations with flag metadata, preserving backend plan order for the hero marquee. */
export function aggregatePlanLocationEntries(plans: CabinetPlan[]): PlanLocationEntry[] {
  const seen = new Map<string, PlanLocationEntry>();
  for (const plan of plans) {
    for (const location of planLocationEntries(plan)) {
      if (!seen.has(location.name)) seen.set(location.name, location);
    }
  }
  return [...seen.values()];
}
