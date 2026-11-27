const SECONDS_PER_DAY = 86_400;

export interface CurrentPlanLabelSource {
  current_plan_name: string | null;
  current_plan_display_name?: string | null;
}

export interface SubscriptionFreezeSource {
  subscription_frozen_at?: string | null;
  subscription_frozen_seconds?: number | null;
}

export type TrafficResetMode = "global_monthly" | "billing_cycle_monthly";

export interface TrafficResetSource {
  traffic_reset_mode?: string | null;
  traffic_reset_at?: string | null;
}

export interface SubscriptionFreeze {
  frozenAt: string;
  remainingDays: number;
}

export function currentPlanLabel(source: CurrentPlanLabelSource | null | undefined): string | null {
  if (!source) return null;
  const displayName = source.current_plan_display_name;
  if (typeof displayName === "string" && displayName.trim() !== "") return displayName;
  return source.current_plan_name;
}

export function trafficResetAt(source: TrafficResetSource | null | undefined): string | null {
  const mode = source?.traffic_reset_mode;
  if (mode !== "global_monthly" && mode !== "billing_cycle_monthly") return null;
  const value = source?.traffic_reset_at;
  if (typeof value !== "string" || value.trim() === "" || Number.isNaN(Date.parse(value))) return null;
  return value;
}

export function subscriptionFreeze(source: SubscriptionFreezeSource | null | undefined): SubscriptionFreeze | null {
  const frozenAt = source?.subscription_frozen_at;
  if (typeof frozenAt !== "string" || frozenAt === "" || Number.isNaN(Date.parse(frozenAt))) return null;
  const seconds = source?.subscription_frozen_seconds;
  const remainingDays = typeof seconds === "number" && Number.isFinite(seconds) && seconds > 0
    ? Math.ceil(seconds / SECONDS_PER_DAY)
    : 0;
  return { frozenAt, remainingDays };
}
