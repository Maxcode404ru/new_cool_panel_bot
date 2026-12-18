import { isPaymentProvider, type PaymentProvider } from "./payment-providers.ts";
import { isMoxinMethodKey } from "./moxin-payment.ts";
import { PAYMENT2328_METHOD_KEY } from "./2328pay-payment.ts";
import { isCisPayMethodKey } from "./cispay-payment.ts";
import { isAnoreMethodKey } from "./anore-payment.ts";
import { canonicalRollyPayMethodKey } from "./rollypay-payment.ts";
import { plategaMethodId } from "./payment-method-utils.ts";
import { isHeleketCurrency, isHeleketMethodKey } from "./heleket-payment.ts";

export interface ShortfallTopupInput {
  plan_id: number;
  period_id?: number;
  payment_provider: PaymentProvider;
  payment_method: string;
  payment_currency?: string;
  promo_code?: string;
  device_addon_quantity?: number;
  is_gift?: boolean;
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
  const isGift = value.is_gift;

  if (
    typeof planId !== "number" ||
    !Number.isSafeInteger(planId) ||
    planId <= 0 ||
    typeof paymentMethod !== "string" ||
    !isPaymentProvider(paymentProvider)
  ) {
    return null;
  }
  if (paymentProvider === "moxin" && !isMoxinMethodKey(paymentMethod)) return null;
  if (paymentProvider === "2328pay" && paymentMethod !== PAYMENT2328_METHOD_KEY) return null;
  if (paymentProvider === "cispay" && !isCisPayMethodKey(paymentMethod)) return null;
  if (paymentProvider === "anore" && !isAnoreMethodKey(paymentMethod)) return null;
  if (paymentProvider === "platega" && plategaMethodId(paymentMethod) === null) return null;
  if (paymentProvider === "heleket") {
    if (!isHeleketMethodKey(paymentMethod)) return null;
    if (!isHeleketCurrency(paymentCurrency)) return null;
  }
  const canonicalMethod = paymentProvider === "rollypay" ? canonicalRollyPayMethodKey(paymentMethod) : paymentMethod;
  if (canonicalMethod === null) return null;
  if (
    paymentProvider !== "heleket" &&
    paymentCurrency !== undefined &&
    (typeof paymentCurrency !== "string" || paymentCurrency.trim() === "")
  ) {
    return null;
  }
  if (
    periodId !== undefined &&
    (typeof periodId !== "number" || !Number.isSafeInteger(periodId) || periodId <= 0)
  ) {
    return null;
  }
  if (promoCode !== undefined && typeof promoCode !== "string") return null;
  if (
    addonQuantity !== undefined &&
    (typeof addonQuantity !== "number" || !Number.isSafeInteger(addonQuantity) || addonQuantity < 0)
  ) {
    return null;
  }
  if (isGift !== undefined && typeof isGift !== "boolean") return null;

  const input: ShortfallTopupInput = {
    plan_id: planId,
    payment_provider: paymentProvider,
    payment_method: canonicalMethod,
  };
  if (paymentProvider === "heleket" && typeof paymentCurrency === "string") input.payment_currency = paymentCurrency;
  if (periodId !== undefined) input.period_id = periodId;
  if (promoCode !== undefined) input.promo_code = promoCode;
  if (addonQuantity !== undefined) input.device_addon_quantity = addonQuantity;
  if (isGift !== undefined) input.is_gift = isGift;
  return input;
}
