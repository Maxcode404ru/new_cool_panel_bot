import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { CisPayPurchaseInput, CisPayTopupInput, CisPayMethodKey } from "../cispay-payment";

export interface CisPayInvoiceResponse {
  payment_id: number;
  payment_uuid: string;
  payment_url: string;
  transaction_id: string;
  order_id: string;
  method_key: CisPayMethodKey;
  rub_amount: string;
  display_amount: string;
  display_currency: "RUB" | "USD";
  markup_percent: string;
  recreate_after_seconds: number;
}

async function createInvoice<T extends CisPayTopupInput | CisPayPurchaseInput>(
  token: string,
  path: string,
  input: T,
): Promise<CisPayInvoiceResponse> {
  const res = await backendFetch(path, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    throw new BackendError(res.status, "Failed to create cisPay payment", await readErrorDetail(res), parseRetryAfterSeconds(res.headers.get("retry-after")));
  }
  return res.json();
}

export function topupBalanceCisPay(token: string, input: CisPayTopupInput): Promise<CisPayInvoiceResponse> {
  return createInvoice(token, "/me/balance/topup/cispay", input);
}

export function purchaseCisPay(token: string, input: CisPayPurchaseInput): Promise<CisPayInvoiceResponse> {
  return createInvoice(token, "/me/subscription/purchase/cispay", input);
}
