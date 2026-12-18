/** 2328pay accepts only crypto; the payer picks coin and network on the hosted page. */
export const PAYMENT2328_METHOD_KEY = "crypto";

export interface Payment2328TopupInput {
  amount: string;
}

export interface Payment2328PurchaseInput {
  plan_id: number;
  period_id: number;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function parsePayment2328TopupInput(value: unknown): Payment2328TopupInput | null {
  if (!isRecord(value)) return null;
  if (typeof value.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(value.amount) || Number(value.amount) <= 0) return null;
  return { amount: value.amount };
}

export function parsePayment2328PurchaseInput(value: unknown): Payment2328PurchaseInput | null {
  if (!isRecord(value)) return null;
  const { plan_id, period_id, device_addon_quantity, is_gift } = value;
  if (!isPositiveId(plan_id) || !isPositiveId(period_id)) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return { plan_id, period_id,
    ...(device_addon_quantity !== undefined ? { device_addon_quantity } : {}),
    ...(is_gift !== undefined ? { is_gift } : {}) };
}

const SAFE_PAYMENT_ERRORS = new Set([
  "account_changed_retry",
  "payment_amount_below_minimum", "payment_amount_above_maximum", "payment_provider_error",
  "payment_provider_disabled", "payment_method_disabled", "2328pay_not_configured",
  "2328pay_configuration_error", "gift_plan_not_public", "remnawave_unavailable",
]);

export function safePayment2328PaymentError(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_PAYMENT_ERRORS.has(detail) ? detail : undefined;
}
