import { parseRetryAfterSeconds } from "@/lib/response-status";
import { backendFetch, readErrorDetail, BackendError } from "./client";
import type { Payment2328PurchaseInput, Payment2328TopupInput } from "../2328pay-payment";

export interface Payment2328InvoiceResponse {
  payment_id: number;
  /** Local payment UUID: the address of the private `/pay/{payment_uuid}` page. */
  payment_uuid: string;
  /** Invoice UUID at 2328pay; never used for local status navigation. */
  provider_uuid: string;
  payment_url: string;
  qr_data: string | null;
  provider: "2328pay";
  method_key: "crypto";
  rub_amount: string;
  markup_percent: string;
  /** Payer amount and currency once a direction is chosen on 2328pay; otherwise both null. */
  display_amount: string | null;
  display_currency: string | null;
  expires_at: string | null;
  recreate_after_seconds?: number;
}

async function createInvoice(token: string, path: string, input: Payment2328TopupInput | Payment2328PurchaseInput): Promise<Payment2328InvoiceResponse> {
  // POST creation is never retried by backendFetch, including after a timeout.
  const response = await backendFetch(path, { method: "POST", token, body: JSON.stringify(input) });
  if (!response.ok) throw new BackendError(response.status, "Failed to create 2328pay payment", await readErrorDetail(response), parseRetryAfterSeconds(response.headers.get("retry-after")));
  return response.json();
}

export function topupBalancePayment2328(token: string, input: Payment2328TopupInput): Promise<Payment2328InvoiceResponse> {
  return createInvoice(token, "/me/balance/topup/2328pay", input);
}

export function purchasePayment2328(token: string, input: Payment2328PurchaseInput): Promise<Payment2328InvoiceResponse> {
  return createInvoice(token, "/me/subscription/purchase/2328pay", input);
}
