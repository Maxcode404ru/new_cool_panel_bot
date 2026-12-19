import { backendFetch, BackendError } from "./client";

export interface PaymentDetail {
  id: number;
  user_id: number;
  kind: "balance" | "subscription" | "shortfall" | "gift";
  payment_type: "balance" | "subscription" | "promo" | "gift";
  provider: string;
  amount: string;
  display_amount: string | number | null;
  currency: string;
  status: string;
  payment_method: string | null;
  /** Canonical English label supplied by the backend; do not derive it from the locale. */
  payment_method_display: string | null;
  plan_name: string | null;
  payment_url?: string | null;
  qr_data: string | null;
  provider_expires_at: string | null;
  created_at: string;
  completed_at: string | null;
  has_plan: boolean;
}

export interface PaymentCheckResult {
  status: string;
  /** Stable machine code when a manual provider check fails; absent on older backends. */
  reason?: string | null;
}

async function getPayment(path: string, token: string): Promise<PaymentDetail> {
  const res = await backendFetch(path, { method: "GET", token });
  if (!res.ok) throw new BackendError(res.status, "Failed to fetch payment details");
  return res.json();
}

async function checkPayment(path: string, token: string): Promise<PaymentCheckResult> {
  const res = await backendFetch(path, { method: "POST", token });
  if (!res.ok) throw new BackendError(res.status, "Failed to check payment status");
  return res.json();
}

/** `paymentUuid` must come from `parsePaymentUuid`; backend routes are addressed by UUID only. */
export function fetchMePayment(token: string, paymentUuid: string): Promise<PaymentDetail> {
  return getPayment(`/me/payments/${paymentUuid}`, token);
}

export function checkMePayment(token: string, paymentUuid: string): Promise<PaymentCheckResult> {
  return checkPayment(`/me/payments/${paymentUuid}/check`, token);
}

export function fetchAdminPayment(token: string, paymentUuid: string): Promise<PaymentDetail> {
  return getPayment(`/admin/payments/${paymentUuid}`, token);
}

export function checkAdminPayment(token: string, paymentUuid: string): Promise<PaymentCheckResult> {
  return checkPayment(`/admin/payments/${paymentUuid}/check`, token);
}
