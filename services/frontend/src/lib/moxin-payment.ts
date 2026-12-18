export type MoxinMethodKey = "sbp" | "crypto";

export interface HostedPaymentInvoice {
  payment_url: string;
  display_amount: string | number | null;
  /** Currency of `display_amount`; absent means RUB. */
  display_currency?: string | null;
  /** Canonical backend label such as `CARD MIR` or `CRYPTO`. */
  payment_method_label?: string | null;
  qr_data: string | null;
  /** Moxin link expiry (RFC3339 with offset); null/absent means unknown. */
  expires_at?: string | null;
}

export function hostedPaymentQrSource(value: string | null): string | null {
  return value && value.length <= 1_000_000 && value.startsWith("iVBORw0KGgo") && /^[A-Za-z0-9+/]+={0,2}$/.test(value)
    ? `data:image/png;base64,${value}` : null;
}

export function isMoxinMethodKey(value: unknown): value is MoxinMethodKey {
  return value === "sbp" || value === "crypto";
}

export interface MoxinTopupInput {
  amount: string;
  method_key: MoxinMethodKey;
}

export interface MoxinPurchaseInput {
  plan_id: number;
  period_id: number;
  method_key: MoxinMethodKey;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseMoxinTopupInput(value: unknown): MoxinTopupInput | null {
  if (!isRecord(value) || !isMoxinMethodKey(value.method_key)) return null;
  if (typeof value.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(value.amount) || Number(value.amount) <= 0) return null;
  return { amount: value.amount, method_key: value.method_key };
}

export function parseMoxinPurchaseInput(value: unknown): MoxinPurchaseInput | null {
  if (!isRecord(value) || !isMoxinMethodKey(value.method_key)) return null;
  const { plan_id, period_id, device_addon_quantity, is_gift } = value;
  if (typeof plan_id !== "number" || !Number.isSafeInteger(plan_id) || plan_id <= 0 ||
      typeof period_id !== "number" || !Number.isSafeInteger(period_id) || period_id <= 0) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return { plan_id, period_id, method_key: value.method_key,
    ...(device_addon_quantity !== undefined ? { device_addon_quantity } : {}),
    ...(is_gift !== undefined ? { is_gift } : {}) };
}

const SAFE_PAYMENT_ERRORS = new Set([
  "account_changed_retry",
  "payment_amount_below_minimum", "payment_amount_above_maximum", "payment_provider_error",
  "payment_method_disabled", "moxin_not_configured", "moxin_configuration_error",
  "gift_plan_not_public", "remnawave_unavailable",
]);

export function safeMoxinPaymentError(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_PAYMENT_ERRORS.has(detail) ? detail : undefined;
}
