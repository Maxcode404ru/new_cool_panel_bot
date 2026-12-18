/** Anore hosted checkout methods; the backend resolves the provider-side method. */
export const ANORE_METHOD_KEYS = ["sbp", "card_mir", "yoomoney", "crypto"] as const;

export type AnoreMethodKey = (typeof ANORE_METHOD_KEYS)[number];

export interface AnoreTopupInput {
  amount: string;
  payment_method: AnoreMethodKey;
}

export interface AnorePurchaseInput {
  plan_id: number;
  period_id: number;
  payment_method: AnoreMethodKey;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function isAnoreMethodKey(value: unknown): value is AnoreMethodKey {
  return typeof value === "string" && (ANORE_METHOD_KEYS as readonly string[]).includes(value);
}

export function parseAnoreTopupInput(value: unknown): AnoreTopupInput | null {
  if (!isRecord(value) || !isAnoreMethodKey(value.payment_method)) return null;
  if (typeof value.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(value.amount) || Number(value.amount) <= 0) return null;
  return { amount: value.amount, payment_method: value.payment_method };
}

export function parseAnorePurchaseInput(value: unknown): AnorePurchaseInput | null {
  if (!isRecord(value) || !isAnoreMethodKey(value.payment_method)) return null;
  const { plan_id, period_id, device_addon_quantity, is_gift } = value;
  if (!isPositiveId(plan_id) || !isPositiveId(period_id)) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return {
    plan_id,
    period_id,
    payment_method: value.payment_method,
    ...(device_addon_quantity !== undefined ? { device_addon_quantity } : {}),
    ...(is_gift !== undefined ? { is_gift } : {}),
  };
}

const SAFE_PAYMENT_ERRORS = new Set([
  "account_changed_retry",
  "payment_amount_below_minimum",
  "payment_amount_above_maximum",
  "payment_provider_error",
  "payment_provider_disabled",
  "payment_method_disabled",
  "anore_not_configured",
  "anore_configuration_error",
  "community_membership_unavailable",
  "gift_plan_not_public",
  "remnawave_unavailable",
]);

export function safeAnorePaymentError(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_PAYMENT_ERRORS.has(detail) ? detail : undefined;
}
