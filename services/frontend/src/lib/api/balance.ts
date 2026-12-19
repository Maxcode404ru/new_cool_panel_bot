import { parseRetryAfterSeconds } from "@/lib/response-status";
import { providerPaymentUrl } from "@/lib/payment-provider-link";
import { backendFetch, readErrorDetail, BackendError } from "./client";

export interface BalanceTopupHeleketResponse {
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

// POST /me/balance/topup/heleket (CabinetAuth)
export async function topupBalanceHeleket(
  token: string,
  input: { amount: number; currency?: string }
): Promise<BalanceTopupHeleketResponse> {
  const res = await backendFetch("/me/balance/topup/heleket", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create Heleket top-up", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export interface BalanceTopupPlategaResponse {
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

// POST /me/balance/topup/platega (CabinetAuth)
export async function topupBalancePlatega(
  token: string,
  input: { amount: number; method_id?: number }
): Promise<BalanceTopupPlategaResponse> {
  const res = await backendFetch("/me/balance/topup/platega", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    const detail = await readErrorDetail(res);
    throw new BackendError(res.status, "Failed to create Platega top-up", detail, parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export type BalanceHistoryStatus = "pending" | "processing" | "completed" | "failed" | "refunded";

export interface BalanceHistoryItem {
  id: number;
  /** Stable UUID for this payment or balance operation; supplied after the backend history migration. */
  uuid?: string | null;
  provider: "stars" | "telegram_stars" | "heleket" | "platega" | "moxin" | "2328pay" | "cispay" | "anore" | "rollypay" | "balance" | "promo" | "gift" | "stars_refund" | "gift_refund";
  payment_type: string;
  /** Normalized origin of an internal balance operation. External providers leave this null. */
  history_source?: "balance" | "promo" | "cashback" | "bonus" | "support" | "referral_reward" | null;
  /** Set only for external-provider payments; the row `uuid` then addresses /pay/{uuid}. */
  payment_id?: number | null;
  /** Provider checkout link, kept only while the payment is `pending`; /pay/{uuid} opens it in a new tab. */
  payment_url?: string | null;
  plan_id?: number | null;
  plan_icon_revision?: number | null;
  plan_name: string | null;
  amount: string;
  currency: string;
  status: BalanceHistoryStatus;
  payment_method: string | null;
  /** Canonical English label supplied by the backend; do not derive it from the locale. */
  payment_method_display?: string | null;
  external_id?: string | null;
  created_at: string;
  completed_at: string | null;
  usd_amount: string | null;
  usd_rub_rate_at_payment: string | null;
  // Present only when provider === "promo" — one row per successful
  // /me/promo/apply call, always status "completed" (activation is instant).
  promo_code?: string | null;
  promo_type?: "balance_topup" | "subscription_days" | "full_plan" | "discount" | null;
  promo_days?: number | null;
  promo_plan_name_ru?: string | null;
  promo_plan_name_en?: string | null;
  promo_discount_percent?: number | null;
}

export interface BalanceHistoryResponse {
  items: BalanceHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}

// GET /me/balance/history (CabinetAuth) — full payment feed (top-ups + subscription payments)
export async function fetchBalanceHistory(
  token: string,
  page: number,
  pageSize: number
): Promise<BalanceHistoryResponse> {
  const res = await backendFetch(`/me/balance/history?page=${page}&page_size=${pageSize}`, {
    method: "GET",
    token,
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to fetch balance top-up history");
  }
  const data = await res.json() as BalanceHistoryResponse;
  return {
    ...data,
    items: data.items.map((item) => ({
      ...item,
      payment_url: item.status === "pending" ? providerPaymentUrl(item.payment_url) : null,
    })),
  };
}
