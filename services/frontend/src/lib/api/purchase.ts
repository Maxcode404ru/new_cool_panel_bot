import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, readErrorDetailUnknown, BackendError } from "./client";
import type { PaymentProvider } from "../payment-providers";

export type { PaymentProvider } from "../payment-providers";

export interface HeleketPurchaseResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url: string;
  order_id: string;
  heleket_uuid: string;
  qr_data: string | null;
  currency: string;
  rub_amount: number;
  crypto_amount: number | null;
  markup_percent: number;
}

// POST /me/subscription/purchase/heleket (CabinetAuth)
export async function purchaseHeleket(
  token: string,
  input: { plan_id: number; period_id: number; currency?: string; device_addon_quantity?: number; is_gift?: boolean }
): Promise<HeleketPurchaseResponse> {
  const res = await backendFetch("/me/subscription/purchase/heleket", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create Heleket payment", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export interface PlategaPurchaseResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url: string;
  transaction_id: string;
  qr_data: string | null;
  method_id: number;
  method_name: string;
  rub_amount: number;
  display_amount: number;
  display_currency: string;
  markup_percent: number;
}

// POST /me/subscription/purchase/platega (CabinetAuth)
export async function purchasePlatega(
  token: string,
  input: { plan_id: number; period_id: number; method_id?: number; device_addon_quantity?: number; is_gift?: boolean }
): Promise<PlategaPurchaseResponse> {
  const res = await backendFetch("/me/subscription/purchase/platega", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create Platega payment", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export type PaymentCheckStatus = "pending" | "processing" | "completed" | "failed" | "cooldown" | "error" | "wrong_amount" | "refunded";

export interface PaymentCheckResponse {
  status: PaymentCheckStatus;
  retry_after?: number | null;
  payment_type?: string;
  /** Stable machine code when a manual provider check fails; absent on older backends. */
  reason?: string | null;
}

// POST /me/subscription/payment/{provider}/{payment_id}/check (CabinetAuth)
// Also used to poll balance top-ups — see BalanceTopup* in balance.ts.
export async function checkPayment(
  token: string,
  provider: PaymentProvider,
  paymentId: number
): Promise<PaymentCheckResponse> {
  const res = await backendFetch(`/me/subscription/payment/${provider}/${paymentId}/check`, {
    method: "POST",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to check payment status", await readErrorDetail(res), parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export interface BalancePurchaseResponse {
  status: "completed";
  /** Null for a gift: the buyer's subscription is not changed. */
  subscription_expires_at: string | null;
  /** Present immediately after a balance gift purchase. */
  gift_code?: string | null;
}

export interface InsufficientBalanceDetail {
  code: "insufficient_balance";
  price: string;
  required_topup: string;
}

export function isInsufficientBalanceDetail(detail: unknown): detail is InsufficientBalanceDetail {
  return (
    typeof detail === "object" && detail !== null && (detail as { code?: unknown }).code === "insufficient_balance"
  );
}

export async function purchaseBalance(
  token: string,
  input: { plan_id: number; period_id: number; device_addon_quantity?: number; is_gift?: boolean }
): Promise<BalancePurchaseResponse> {
  const res = await backendFetch("/me/subscription/purchase/balance", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to purchase with balance", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export interface ShortfallTopupResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url?: string | null;
  qr_data: string | null;
  provider: PaymentProvider;
  method_key: string;
  currency: string;
  rub_amount: number;
  display_amount: number | null;
  display_currency: string | null;
  markup_percent: number;
  shortfall_rub: number;
  topup_amount_rub: number;
  recreate_after_seconds?: number;
  expires_at?: string | null;
}

export async function purchaseTopupShortfall(
  token: string,
  input: {
    plan_id: number;
    period_id?: number;
    payment_provider: PaymentProvider;
    payment_method: string;
    payment_currency?: string;
    promo_code?: string;
    device_addon_quantity?: number;
    is_gift?: boolean;
  }
): Promise<ShortfallTopupResponse> {
  const res = await backendFetch("/me/subscription/purchase/topup-shortfall", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetailUnknown(res);
    throw new BackendError(res.status, "Failed to create shortfall top-up", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}
