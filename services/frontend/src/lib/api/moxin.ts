import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { MoxinMethodKey, MoxinTopupInput, MoxinPurchaseInput } from "../moxin-payment";

export interface MoxinInvoiceResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url: string;
  payment_link_id: string;
  qr_data: string | null;
  provider: "moxin";
  method_key: MoxinMethodKey;
  rub_amount: string;
  display_amount: string;
  display_currency: "RUB";
  markup_percent: string;
  recreate_after_seconds?: number;
  expires_at?: string | null;
}

async function createInvoice(token: string, path: string, input: MoxinTopupInput | MoxinPurchaseInput): Promise<MoxinInvoiceResponse> {
  // POST creation is never retried by backendFetch, including after a timeout.
  const response = await backendFetch(path, { method: "POST", token, body: JSON.stringify(input) });
  if (!response.ok) throw new BackendError(response.status, "Failed to create Moxin payment", await readErrorDetail(response), parseRetryAfterSeconds(response.headers.get("retry-after")));
  return response.json();
}

export function topupBalanceMoxin(token: string, input: MoxinTopupInput): Promise<MoxinInvoiceResponse> {
  return createInvoice(token, "/me/balance/topup/moxin", input);
}

export function purchaseMoxin(token: string, input: MoxinPurchaseInput): Promise<MoxinInvoiceResponse> {
  return createInvoice(token, "/me/subscription/purchase/moxin", input);
}
