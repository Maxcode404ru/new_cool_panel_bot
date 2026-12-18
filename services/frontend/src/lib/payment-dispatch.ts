import type { PublicPaymentMethod, PublicPaymentMethodOption } from "./api/payment-methods.ts";
import { PAYMENT_PROVIDERS, isPaymentProvider, type PaymentProvider } from "./payment-providers.ts";
import { isAnoreMethodKey } from "./anore-payment.ts";
import { isCisPayMethodKey } from "./cispay-payment.ts";
import { HELEKET_METHOD_KEY, isHeleketCurrency, isHeleketMethodKey } from "./heleket-payment.ts";
import { isMoxinMethodKey } from "./moxin-payment.ts";
import { PAYMENT2328_METHOD_KEY } from "./2328pay-payment.ts";
import { paymentOptionCoin } from "./payment-method-options.ts";
import { plategaMethodId } from "./payment-method-utils.ts";
import { isRollyPayMethodKey } from "./rollypay-payment.ts";

export const PAYMENT_METHOD_PROVIDERS = [...PAYMENT_PROVIDERS, "stars"] as const;
export type PaymentMethodProvider = (typeof PAYMENT_METHOD_PROVIDERS)[number];

export const PAYMENT_METHOD_SCENARIOS = ["topup", "purchase", "gift", "shortfall", "public"] as const;
export type PaymentMethodScenario = (typeof PAYMENT_METHOD_SCENARIOS)[number];

export interface InvoiceDispatchPlan {
  kind: "invoice";
  provider: PaymentProvider;
  route: string;
  body: Record<string, unknown>;
}

export interface StarsDispatchPlan {
  kind: "stars";
  provider: "stars";
  route: null;
  body: null;
}

export type PaymentDispatchPlan = InvoiceDispatchPlan | StarsDispatchPlan;

export interface TopupDispatchInput {
  catalog: unknown;
  method: unknown;
  option?: unknown;
  amount: unknown;
}

export interface PurchaseDispatchInput {
  catalog: unknown;
  method: unknown;
  option?: unknown;
  planId: unknown;
  periodId: unknown;
  addonQuantity?: unknown;
  carriedAddonQuantity?: unknown;
  isGift?: unknown;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasOwn(record: Record<string, unknown>, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(record, key);
}

function isPositiveSafeInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

function isNonNegativeSafeInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function isPositiveAmount(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

export function isPaymentMethodProvider(value: unknown): value is PaymentMethodProvider {
  return isPaymentProvider(value) || value === "stars";
}

export function isSupportedPaymentMethodPair(provider: unknown, methodKey: unknown): boolean {
  if (!isPaymentMethodProvider(provider) || typeof methodKey !== "string") return false;
  switch (provider) {
    case "heleket":
      return isHeleketMethodKey(methodKey);
    case "platega":
      return plategaMethodId(methodKey) !== null;
    case "moxin":
      return isMoxinMethodKey(methodKey);
    case "2328pay":
      return methodKey === PAYMENT2328_METHOD_KEY;
    case "cispay":
      return isCisPayMethodKey(methodKey);
    case "anore":
      return isAnoreMethodKey(methodKey);
    case "rollypay":
      return isRollyPayMethodKey(methodKey);
    case "stars":
      return methodKey === "stars";
    default:
      return false;
  }
}

export function isPaymentMethodSupportedForScenario(
  provider: unknown,
  methodKey: unknown,
  scenario: unknown,
): boolean {
  if (!isSupportedPaymentMethodPair(provider, methodKey)) return false;
  switch (scenario) {
    case "topup":
    case "purchase":
    case "public":
      return true;
    case "gift":
    case "shortfall":
      return provider !== "stars";
    default:
      return false;
  }
}

function isPaymentMethodScenario(value: unknown): value is PaymentMethodScenario {
  return typeof value === "string" && (PAYMENT_METHOD_SCENARIOS as readonly string[]).includes(value);
}

function sanitizeOption(value: unknown): PublicPaymentMethodOption | null {
  if (!isRecord(value)) return null;
  if (!hasOwn(value, "option_key") || typeof value.option_key !== "string" || value.option_key.trim() === "") {
    return null;
  }
  if (hasOwn(value, "display_name") && value.display_name !== undefined && typeof value.display_name !== "string") {
    return null;
  }
  if (
    hasOwn(value, "min_amount_rub") &&
    value.min_amount_rub !== undefined &&
    (typeof value.min_amount_rub !== "number" || !Number.isFinite(value.min_amount_rub) || value.min_amount_rub < 0)
  ) {
    return null;
  }
  const option: PublicPaymentMethodOption = {
    option_key: value.option_key,
    display_name: typeof value.display_name === "string" ? value.display_name : value.option_key,
  };
  if (typeof value.min_amount_rub === "number") option.min_amount_rub = value.min_amount_rub;
  return option;
}

function sanitizePaymentMethod(value: unknown): PublicPaymentMethod | null {
  if (!isRecord(value)) return null;
  if (!hasOwn(value, "provider") || typeof value.provider !== "string") return null;
  if (!hasOwn(value, "method_key") || typeof value.method_key !== "string") return null;
  if (!isPaymentMethodProvider(value.provider)) return null;
  if (!isSupportedPaymentMethodPair(value.provider, value.method_key)) return null;

  for (const field of ["display_name", "display_name_ru", "display_name_en", "markup_percent"]) {
    if (hasOwn(value, field) && value[field] !== undefined && typeof value[field] !== "string") return null;
  }
  if (
    hasOwn(value, "priority") &&
    value.priority !== undefined &&
    (typeof value.priority !== "number" || !Number.isFinite(value.priority))
  ) {
    return null;
  }
  if (
    hasOwn(value, "min_amount_rub") &&
    value.min_amount_rub !== undefined &&
    (typeof value.min_amount_rub !== "number" || !Number.isFinite(value.min_amount_rub) || value.min_amount_rub < 0)
  ) {
    return null;
  }
  if (hasOwn(value, "options") && value.options !== undefined && !Array.isArray(value.options)) return null;

  const rawOptions = Array.isArray(value.options) ? value.options : [];
  let options = rawOptions
    .map(sanitizeOption)
    .filter((option): option is PublicPaymentMethodOption => option !== null);
  if (value.provider === "heleket") {
    options = options.filter((option) => isHeleketCurrency(option.option_key) && paymentOptionCoin(option.option_key) === "USDT");
    if (options.length === 0) return null;
  }

  const method: PublicPaymentMethod = {
    provider: value.provider,
    method_key: value.method_key,
    display_name: typeof value.display_name === "string" ? value.display_name : "",
    display_name_ru: typeof value.display_name_ru === "string" ? value.display_name_ru : "",
    display_name_en: typeof value.display_name_en === "string" ? value.display_name_en : "",
    markup_percent: typeof value.markup_percent === "string" ? value.markup_percent : "0",
    priority: typeof value.priority === "number" ? value.priority : 0,
    options,
  };
  if (typeof value.min_amount_rub === "number") method.min_amount_rub = value.min_amount_rub;
  return method;
}

/** Runtime-validate catalog JSON and keep only supported canonical pairs. */
export function sanitizePaymentMethodCatalog(value: unknown): PublicPaymentMethod[] {
  if (!Array.isArray(value)) return [];
  const methods: PublicPaymentMethod[] = [];
  const seen = new Set<string>();
  for (const item of value) {
    const method = sanitizePaymentMethod(item);
    if (!method) continue;
    const key = `${method.provider}:${method.method_key}`;
    if (seen.has(key)) continue;
    seen.add(key);
    methods.push(method);
  }
  return methods;
}

export function filterPaymentMethodsForScenario(value: unknown, scenario: PaymentMethodScenario): PublicPaymentMethod[] {
  if (!isPaymentMethodScenario(scenario)) return [];
  return sanitizePaymentMethodCatalog(value).filter((method) =>
    isPaymentMethodSupportedForScenario(method.provider, method.method_key, scenario)
  );
}

export const sanitizePaymentMethodCatalogForScenario = filterPaymentMethodsForScenario;

function resolveAvailableMethod(
  catalog: unknown,
  selected: unknown,
  scenario: PaymentMethodScenario,
): PublicPaymentMethod | null {
  if (!isRecord(selected)) return null;
  if (!hasOwn(selected, "provider") || !hasOwn(selected, "method_key")) return null;
  const provider = selected.provider;
  const methodKey = selected.method_key;
  if (typeof provider !== "string" || typeof methodKey !== "string") return null;
  if (!isPaymentMethodSupportedForScenario(provider, methodKey, scenario)) return null;
  const methods = filterPaymentMethodsForScenario(catalog, scenario);
  return methods.find((method) => method.provider === provider && method.method_key === methodKey) ?? null;
}

function resolveHeleketCurrency(method: PublicPaymentMethod, selectedOption: unknown): string | null {
  if (method.provider !== "heleket" || !isHeleketMethodKey(method.method_key)) return null;
  if (!isRecord(selectedOption) || !hasOwn(selectedOption, "option_key")) return null;
  const optionKey = selectedOption.option_key;
  if (typeof optionKey !== "string" || !isHeleketCurrency(optionKey)) return null;
  const catalogOption = method.options.find(
    (option) => option.option_key === optionKey && isHeleketCurrency(option.option_key),
  );
  if (!catalogOption) return null;
  return paymentOptionCoin(catalogOption.option_key);
}

function invoicePlan(provider: PaymentProvider, route: string, body: Record<string, unknown>): InvoiceDispatchPlan {
  return { kind: "invoice", provider, route, body };
}

export function planTopupDispatch(input: TopupDispatchInput): PaymentDispatchPlan | null {
  if (!isRecord(input)) return null;
  if (!isPositiveAmount(input.amount)) return null;
  const method = resolveAvailableMethod(input.catalog, input.method, "topup");
  if (!method) return null;
  const provider = method.provider;
  if (provider === "stars") {
    return { kind: "stars", provider: "stars", route: null, body: null };
  }
  const route = `/api/cabinet/balance/topup/${provider}`;
  const amount = input.amount;
  switch (provider) {
    case "heleket": {
      if (!isHeleketMethodKey(method.method_key)) return null;
      const currency = resolveHeleketCurrency(method, input.option);
      if (!currency) return null;
      return invoicePlan(provider, route, { amount, currency });
    }
    case "platega": {
      const methodId = plategaMethodId(method.method_key);
      if (methodId === null) return null;
      return invoicePlan(provider, route, { amount, method_id: methodId });
    }
    case "moxin": {
      if (!isMoxinMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { amount: amount.toFixed(2), method_key: method.method_key });
    }
    case "2328pay": {
      if (method.method_key !== PAYMENT2328_METHOD_KEY) return null;
      return invoicePlan(provider, route, { amount: amount.toFixed(2) });
    }
    case "cispay": {
      if (!isCisPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { amount: amount.toFixed(2), payment_method: method.method_key });
    }
    case "anore": {
      if (!isAnoreMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { amount: amount.toFixed(2), payment_method: method.method_key });
    }
    case "rollypay": {
      if (!isRollyPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { amount: amount.toFixed(2), payment_method: method.method_key });
    }
    default:
      return null;
  }
}

function purchaseFlags(input: PurchaseDispatchInput): {
  planId: number;
  periodId: number;
  addonQuantity: number;
  carriedAddonQuantity: number;
  isGift: boolean;
} | null {
  if (!isRecord(input)) return null;
  const planId = input.planId;
  const periodId = input.periodId;
  const addonQuantity = input.addonQuantity === undefined ? 0 : input.addonQuantity;
  const carriedAddonQuantity = input.carriedAddonQuantity === undefined ? 0 : input.carriedAddonQuantity;
  const isGift = input.isGift === undefined ? false : input.isGift;
  if (!isPositiveSafeInteger(planId) || !isPositiveSafeInteger(periodId)) return null;
  if (!isNonNegativeSafeInteger(addonQuantity)) return null;
  if (!isNonNegativeSafeInteger(carriedAddonQuantity)) return null;
  if (typeof isGift !== "boolean") return null;
  return { planId, periodId, addonQuantity, carriedAddonQuantity, isGift };
}

export function planPurchaseDispatch(input: PurchaseDispatchInput): PaymentDispatchPlan | null {
  const flags = purchaseFlags(input);
  if (!flags) return null;
  const { planId, periodId, addonQuantity, carriedAddonQuantity, isGift } = flags;
  const scenario: PaymentMethodScenario = isGift ? "gift" : "purchase";
  const method = resolveAvailableMethod(input.catalog, input.method, scenario);
  if (!method) return null;
  const provider = method.provider;
  if (provider === "stars") {
    if (isGift || addonQuantity + carriedAddonQuantity > 0) return null;
    return { kind: "stars", provider: "stars", route: null, body: null };
  }
  const route = `/api/cabinet/subscription/purchase/${provider}`;
  const common = { plan_id: planId, period_id: periodId, device_addon_quantity: addonQuantity, is_gift: isGift };
  switch (provider) {
    case "heleket": {
      if (!isHeleketMethodKey(method.method_key)) return null;
      const currency = resolveHeleketCurrency(method, input.option);
      if (!currency) return null;
      return invoicePlan(provider, route, { ...common, currency });
    }
    case "platega": {
      const methodId = plategaMethodId(method.method_key);
      if (methodId === null) return null;
      return invoicePlan(provider, route, { ...common, method_id: methodId });
    }
    case "moxin": {
      if (!isMoxinMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { ...common, method_key: method.method_key });
    }
    case "2328pay": {
      if (method.method_key !== PAYMENT2328_METHOD_KEY) return null;
      return invoicePlan(provider, route, common);
    }
    case "cispay": {
      if (!isCisPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { ...common, payment_method: method.method_key });
    }
    case "anore": {
      if (!isAnoreMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { ...common, payment_method: method.method_key });
    }
    case "rollypay": {
      if (!isRollyPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, { ...common, payment_method: method.method_key });
    }
    default:
      return null;
  }
}

export function planShortfallDispatch(input: PurchaseDispatchInput): PaymentDispatchPlan | null {
  const flags = purchaseFlags(input);
  if (!flags) return null;
  const { planId, periodId, addonQuantity, isGift } = flags;
  const method = resolveAvailableMethod(input.catalog, input.method, "shortfall");
  if (!method) return null;
  const provider = method.provider;
  if (provider === "stars" || !isPaymentProvider(provider)) return null;
  const route = "/api/cabinet/subscription/purchase/topup-shortfall";
  const base = {
    plan_id: planId,
    period_id: periodId,
    payment_method: method.method_key,
    payment_provider: provider,
    device_addon_quantity: addonQuantity,
    is_gift: isGift,
  };
  switch (provider) {
    case "heleket": {
      if (!isHeleketMethodKey(method.method_key)) return null;
      const currency = resolveHeleketCurrency(method, input.option);
      if (!currency) return null;
      return invoicePlan(provider, route, { ...base, payment_currency: currency });
    }
    case "platega": {
      if (plategaMethodId(method.method_key) === null) return null;
      return invoicePlan(provider, route, base);
    }
    case "moxin": {
      if (!isMoxinMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, base);
    }
    case "2328pay": {
      if (method.method_key !== PAYMENT2328_METHOD_KEY) return null;
      return invoicePlan(provider, route, base);
    }
    case "cispay": {
      if (!isCisPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, base);
    }
    case "anore": {
      if (!isAnoreMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, base);
    }
    case "rollypay": {
      if (!isRollyPayMethodKey(method.method_key)) return null;
      return invoicePlan(provider, route, base);
    }
    default:
      return null;
  }
}

/** When a response exposes a provider (and always for shortfall), it must match the expected one. */
export function paymentResponseMatchesProvider(
  response: unknown,
  provider: PaymentProvider,
  options: { requireProvider?: boolean } = {},
): boolean {
  if (!isPaymentProvider(provider) || !isRecord(response)) return false;
  if (!hasOwn(response, "provider")) return options.requireProvider !== true;
  return response.provider === provider;
}
