import { providerPaymentUrl } from "./payment-provider-link.ts";

/** Owner payment details keep only a safe provider link, and only while the invoice is unpaid. */
export function ownerPaymentDetail<T extends { status: string; payment_url?: unknown }>(payment: T): Omit<T, "payment_url"> & { payment_url: string | null } {
  return { ...payment, payment_url: payment.status === "pending" ? providerPaymentUrl(payment.payment_url) : null };
}
