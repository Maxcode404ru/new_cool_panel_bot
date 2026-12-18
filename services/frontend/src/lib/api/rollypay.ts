import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { RollyPayMethodKey, RollyPayPurchaseInput, RollyPayTopupInput } from "../rollypay-payment";

export interface RollyPayInvoiceResponse {
  payment_id: number;
  /** Address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  payment_url: string;
  transaction_id: string;
  order_id: string;
  method_key: RollyPayMethodKey;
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
  input: RollyPayTopupInput | RollyPayPurchaseInput,
): Promise<RollyPayInvoiceResponse> {
  // POST creation is never retried by backendFetch, including after a timeout.
  const response = await backendFetch(path, { method: "POST", token, body: JSON.stringify(input) });
  if (!response.ok) {
    throw new BackendError(
      response.status,
      "Failed to create RollyPay payment",
      await readErrorDetail(response),
      parseRetryAfterSeconds(response.headers.get("retry-after")),
    );
  }
  return response.json();
}

export function topupBalanceRollyPay(token: string, input: RollyPayTopupInput): Promise<RollyPayInvoiceResponse> {
  return createInvoice(token, "/me/balance/topup/rollypay", input);
}

export function purchaseRollyPay(token: string, input: RollyPayPurchaseInput): Promise<RollyPayInvoiceResponse> {
  return createInvoice(token, "/me/subscription/purchase/rollypay", input);
}
