export const CISPAY_METHOD_KEYS = ["sbp", "card_mir", "crypto"] as const;

export type CisPayMethodKey = (typeof CISPAY_METHOD_KEYS)[number];

export interface CisPayTopupInput {
  amount: string;
  payment_method: CisPayMethodKey;
}

export interface CisPayPurchaseInput {
  plan_id: number;
  period_id: number;
  payment_method: CisPayMethodKey;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function isCisPayMethodKey(value: unknown): value is CisPayMethodKey {
  return typeof value === "string" && (CISPAY_METHOD_KEYS as readonly string[]).includes(value);
}

export function parseCisPayTopupInput(value: unknown): CisPayTopupInput | null {
  if (!isRecord(value) || !isCisPayMethodKey(value.payment_method)) return null;
  if (typeof value.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(value.amount) || Number(value.amount) <= 0) return null;
  return { amount: value.amount, payment_method: value.payment_method };
}

export function parseCisPayPurchaseInput(value: unknown): CisPayPurchaseInput | null {
  if (!isRecord(value) || !isCisPayMethodKey(value.payment_method)) return null;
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
  "cispay_not_configured",
  "cispay_configuration_error",
  "gift_plan_not_public",
  "remnawave_unavailable",
]);

export function safeCisPayPaymentError(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_PAYMENT_ERRORS.has(detail) ? detail : undefined;
}
