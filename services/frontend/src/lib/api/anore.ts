import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { AnoreMethodKey, AnorePurchaseInput, AnoreTopupInput } from "../anore-payment";

export interface AnoreInvoiceResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url: string;
  transaction_id: string;
  order_id: string;
  method_key: AnoreMethodKey;
  rub_amount: string;
  display_amount: string;
  display_currency: "RUB";
  markup_percent: string;
  recreate_after_seconds: number;
  expires_at: string | null;
}

async function createInvoice(
  token: string,
  path: string,
  input: AnoreTopupInput | AnorePurchaseInput,
): Promise<AnoreInvoiceResponse> {
  // POST creation is never retried by backendFetch, including after a timeout.
  const response = await backendFetch(path, { method: "POST", token, body: JSON.stringify(input) });
  if (!response.ok) {
    throw new BackendError(
      response.status,
      "Failed to create Anore payment",
      await readErrorDetail(response),
      parseRetryAfterSeconds(response.headers.get("retry-after")),
    );
  }
  return response.json();
}

export function topupBalanceAnore(token: string, input: AnoreTopupInput): Promise<AnoreInvoiceResponse> {
  return createInvoice(token, "/me/balance/topup/anore", input);
}

export function purchaseAnore(token: string, input: AnorePurchaseInput): Promise<AnoreInvoiceResponse> {
  return createInvoice(token, "/me/subscription/purchase/anore", input);
}
