import { isPaymentProvider, type PaymentProvider } from "./payment-providers.ts";
import { isMoxinMethodKey } from "./moxin-payment.ts";
import { PAYMENT2328_METHOD_KEY } from "./2328pay-payment.ts";
import { isCisPayMethodKey } from "./cispay-payment.ts";

export interface ShortfallTopupInput {
  plan_id: number;
  period_id?: number;
  payment_provider: PaymentProvider;
  payment_method: string;
  payment_currency?: string;
  promo_code?: string;
  device_addon_quantity?: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseShortfallTopupInput(value: unknown): ShortfallTopupInput | null {
  if (!isRecord(value)) return null;

  const planId = value.plan_id;
  const periodId = value.period_id;
  const paymentProvider = value.payment_provider;
  const paymentMethod = value.payment_method;
  const paymentCurrency = value.payment_currency;
  const promoCode = value.promo_code;
  const addonQuantity = value.device_addon_quantity;

  if (
    typeof planId !== "number" ||
    !Number.isFinite(planId) ||
    typeof paymentMethod !== "string" ||
    !isPaymentProvider(paymentProvider)
  ) {
    return null;
  }
  const hostedCurrency = paymentProvider === "moxin" || paymentProvider === "2328pay" || paymentProvider === "cispay";
  if (paymentProvider === "moxin" && !isMoxinMethodKey(paymentMethod)) return null;
  if (paymentProvider === "2328pay" && paymentMethod !== PAYMENT2328_METHOD_KEY) return null;
  if (paymentProvider === "cispay" && !isCisPayMethodKey(paymentMethod)) return null;
  if (!hostedCurrency && paymentCurrency !== undefined && (typeof paymentCurrency !== "string" || paymentCurrency.trim() === "")) {
    return null;
  }
  if (periodId !== undefined && (typeof periodId !== "number" || !Number.isFinite(periodId))) return null;
  if (promoCode !== undefined && typeof promoCode !== "string") return null;
  if (
    addonQuantity !== undefined &&
    (typeof addonQuantity !== "number" || !Number.isInteger(addonQuantity) || addonQuantity < 0)
  ) {
    return null;
  }

  const input: ShortfallTopupInput = {
    plan_id: planId,
    payment_provider: paymentProvider,
    payment_method: paymentMethod,
  };
  if (!hostedCurrency && typeof paymentCurrency === "string") input.payment_currency = paymentCurrency;
  if (periodId !== undefined) input.period_id = periodId;
  if (promoCode !== undefined) input.promo_code = promoCode;
  if (addonQuantity !== undefined) input.device_addon_quantity = addonQuantity;
  return input;
}
