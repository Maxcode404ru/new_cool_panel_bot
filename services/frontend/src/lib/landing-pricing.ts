import type { CabinetPlan } from "./api/plans";
import {
  catalogPeriodDurations,
  planPriceForDuration,
  planPriceOptions,
  type PlanPriceOption,
} from "./public-plans.ts";

export type LandingPlanKind = "periodic" | "trial" | "daily";

export function landingPlanKind(planType: string): LandingPlanKind {
  return planType === "trial" || planType === "daily" ? planType : "periodic";
}

/** Keeps the chosen period when still offered, otherwise falls back to the shortest one. */
export function resolveLandingDuration(plans: CabinetPlan[], selected: number | null): number | null {
  const durations = catalogPeriodDurations(plans);
  if (selected !== null && durations.includes(selected)) return selected;
  return durations[0] ?? null;
}

export interface LandingPlanEntry {
  plan: CabinetPlan;
  option: PlanPriceOption;
}

export function selectLandingPlans(plans: CabinetPlan[], duration: number | null): LandingPlanEntry[] {
  return plans
    .map((plan) => {
      const option = duration === null
        ? planPriceOptions(plan)[0] ?? null
        : planPriceForDuration(plan, duration);
      return option ? { plan, option } : null;
    })
    .filter((entry): entry is LandingPlanEntry => entry !== null);
}

export function landingCarouselEnabled(planCount: number): boolean {
  return planCount > 3;
}

export function landingHighlightedIndex(planCount: number): number {
  return planCount > 1 ? Math.floor(planCount / 2) : -1;
}

export function resolveLandingPlanDescription(
  plan: Pick<CabinetPlan, "description">,
  kind: LandingPlanKind,
  fallback: Record<LandingPlanKind, string>,
): string {
  return plan.description?.trim() || fallback[kind];
}

export interface LandingArrowState {
  prev: boolean;
  next: boolean;
}

export function landingArrowState(scrollLeft: number, clientWidth: number, scrollWidth: number): LandingArrowState {
  return {
    prev: scrollLeft > 2,
    next: scrollLeft + clientWidth < scrollWidth - 2,
  };
}

export function landingDragMoved(startX: number, clientX: number, threshold = 4): boolean {
  return Math.abs(clientX - startX) > threshold;
}

export function landingDragScrollLeft(startLeft: number, startX: number, clientX: number): number {
  return Math.max(0, startLeft - (clientX - startX));
}

export interface LandingDragUpdate {
  moved: boolean;
  scrollLeft: number;
}

export function landingDragUpdate({
  startLeft,
  startX,
  clientX,
  alreadyMoved,
}: {
  startLeft: number;
  startX: number;
  clientX: number;
  alreadyMoved: boolean;
}): LandingDragUpdate {
  const moved = alreadyMoved || landingDragMoved(startX, clientX);
  return {
    moved,
    scrollLeft: moved ? landingDragScrollLeft(startLeft, startX, clientX) : startLeft,
  };
}

/** A real drag suppresses the follow-up click; a simple click keeps navigation working. */
export function landingClickSuppressedAfterDrag(dragMoved: boolean): boolean {
  return dragMoved;
}
