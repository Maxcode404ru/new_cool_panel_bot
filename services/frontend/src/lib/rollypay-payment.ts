/** RollyPay hosted checkout methods; the backend maps them to RollyPay payment methods. */
export const ROLLYPAY_METHOD_KEYS = ["sbp", "card_mir", "crypto"] as const;

export type RollyPayMethodKey = (typeof ROLLYPAY_METHOD_KEYS)[number];

/** Legacy request aliases accepted by the backend; new code sends only canonical keys. */
const ROLLYPAY_METHOD_ALIASES: Record<string, RollyPayMethodKey> = {
  card: "card_mir",
  mir_card: "card_mir",
};

export interface RollyPayTopupInput {
  amount: string;
  payment_method: RollyPayMethodKey;
}

export interface RollyPayPurchaseInput {
  plan_id: number;
  period_id: number;
  payment_method: RollyPayMethodKey;
  device_addon_quantity?: number;
  is_gift?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function isRollyPayMethodKey(value: unknown): value is RollyPayMethodKey {
  return typeof value === "string" && (ROLLYPAY_METHOD_KEYS as readonly string[]).includes(value);
}

/** Canonical method key, mapping the temporary `card`/`mir_card` aliases to `card_mir`. */
export function canonicalRollyPayMethodKey(value: unknown): RollyPayMethodKey | null {
  if (typeof value !== "string") return null;
  const normalized = value.trim().toLowerCase();
  if (isRollyPayMethodKey(normalized)) return normalized;
  if (!Object.prototype.hasOwnProperty.call(ROLLYPAY_METHOD_ALIASES, normalized)) return null;
  return ROLLYPAY_METHOD_ALIASES[normalized] ?? null;
}

export function parseRollyPayTopupInput(value: unknown): RollyPayTopupInput | null {
  if (!isRecord(value)) return null;
  const paymentMethod = canonicalRollyPayMethodKey(value.payment_method);
  if (!paymentMethod) return null;
  if (typeof value.amount !== "string" || !/^\d{1,10}(?:\.\d{1,2})?$/.test(value.amount) || Number(value.amount) <= 0) return null;
  return { amount: value.amount, payment_method: paymentMethod };
}

export function parseRollyPayPurchaseInput(value: unknown): RollyPayPurchaseInput | null {
  if (!isRecord(value)) return null;
  const paymentMethod = canonicalRollyPayMethodKey(value.payment_method);
  if (!paymentMethod) return null;
  const { plan_id, period_id, device_addon_quantity, is_gift } = value;
  if (!isPositiveId(plan_id) || !isPositiveId(period_id)) return null;
  if (device_addon_quantity !== undefined && (typeof device_addon_quantity !== "number" ||
      !Number.isSafeInteger(device_addon_quantity) || device_addon_quantity < 0)) return null;
  if (is_gift !== undefined && typeof is_gift !== "boolean") return null;
  return {
    plan_id,
    period_id,
    payment_method: paymentMethod,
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
  "rollypay_not_configured",
  "rollypay_configuration_error",
  "community_membership_unavailable",
  "gift_plan_not_public",
  "remnawave_unavailable",
]);

export function safeRollyPayPaymentError(detail: unknown): string | undefined {
  return typeof detail === "string" && SAFE_PAYMENT_ERRORS.has(detail) ? detail : undefined;
}
