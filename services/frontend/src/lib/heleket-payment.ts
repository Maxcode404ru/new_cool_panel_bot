export const HELEKET_METHOD_KEY = "crypto" as const;

export type HeleketMethodKey = typeof HELEKET_METHOD_KEY;

export interface HeleketTopupInput {
  amount: number;
  currency: string;
}

export interface HeleketPurchaseInput {
  plan_id: number;
  period_id: number;
  currency: string;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isPositiveAmount(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

export function isHeleketMethodKey(value: unknown): value is HeleketMethodKey {
  return value === HELEKET_METHOD_KEY;
}

const HELEKET_USDT_CURRENCY = /^USDT(?::[A-Za-z0-9_-]{1,27})?$/i;

/** Explicit USDT coin or USDT option key; never defaults an absent currency. */
export function isHeleketCurrency(value: unknown): value is string {
  return typeof value === "string" && value.length <= 32 && HELEKET_USDT_CURRENCY.test(value);
}

export function parseHeleketTopupInput(value: unknown): HeleketTopupInput | null {
  if (!isRecord(value)) return null;
  if (!isPositiveAmount(value.amount) || !isHeleketCurrency(value.currency)) return null;
  return { amount: value.amount, currency: value.currency };
}

export function parseHeleketPurchaseInput(value: unknown): HeleketPurchaseInput | null {
  if (!isRecord(value)) return null;
  const { plan_id, period_id, currency, device_addon_quantity, is_gift } = value;
  if (!isPositiveId(plan_id) || !isPositiveId(period_id) || !isHeleketCurrency(currency)) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return {
    plan_id,
    period_id,
    currency,
    ...(device_addon_quantity !== undefined ? { device_addon_quantity } : {}),
    ...(is_gift !== undefined ? { is_gift } : {}),
  };
}
