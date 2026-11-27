"use client";

import Link from "next/link";
import { Check, X, LoaderCircle, CircleAlert } from "lucide-react";
import { buttonVariants } from "@/components/ui/button-variants";
import { HostedPaymentDetails } from "@/components/cabinet/hosted-payment-details";
import type { HostedPaymentInvoice } from "@/lib/moxin-payment";
import { formatCountdown, type PaymentDisplayStatus } from "@/lib/payment-status";
import type { Translations } from "@/lib/i18n";

export interface PaymentStatusView {
  kind: "balance" | "subscription" | "shortfall";
  hasPlan: boolean;
  invoice: HostedPaymentInvoice | null;
  status: PaymentDisplayStatus;
}

interface Props {
  payment: PaymentStatusView;
  t: Translations["payment_status"];
  invoiceT: Translations["balance"];
  inline?: boolean;
  /** Validated provider checkout link; shown as a button only while the invoice is payable. */
  paymentUrl?: string | null;
  remaining: number;
  linkRemaining: number | null;
  onNewPayment: () => void;
  onApproved: () => void;
  actionBusy: boolean;
  error: string | null;
}

export function PaymentStatusContent({ payment, t, invoiceT, inline = false, paymentUrl = null, remaining, linkRemaining, onNewPayment, onApproved, actionBusy, error }: Props) {
  const { status } = payment;
  // The backend stays the source of truth: an expired link keeps polling, it is only no longer offered for payment.
  const linkExpired = status === "waiting" && linkRemaining === 0;
  const payable = status === "waiting" && !linkExpired;
  const hint = status === "approved"
    ? payment.kind === "balance" ? t.approved_balance_hint : payment.kind === "shortfall" ? t.approved_shortfall_hint : t.approved_subscription_hint
    : linkExpired ? t.link_expired_hint : t[`${status}_hint`];
  const primary = buttonVariants({ variant: "primary", className: "w-full", size: "sm" });
  const secondary = buttonVariants({ variant: "secondary", className: "w-full", size: "sm" });
  const canCreate = status === "cancelled" || linkExpired || (inline && status === "waiting");

  return (
    <div className="space-y-4 text-center" data-payment-status={status}>
      <div aria-live="polite" aria-atomic="true" className="space-y-3">
        {status === "processing" && <LoaderCircle aria-hidden className="mx-auto h-10 w-10 text-yellow-500 motion-safe:animate-spin" />}
        {status === "approved" && <Check aria-hidden className="mx-auto h-10 w-10 text-green-500" />}
        {status === "cancelled" && <X aria-hidden className="mx-auto h-10 w-10 text-red-500" />}
        {status === "attention" && <CircleAlert aria-hidden className="mx-auto h-10 w-10 text-yellow-500" />}
        <h2 id={inline ? undefined : "payment-status-title"} className="text-base font-semibold">{linkExpired ? t.link_expired : t[status]}</h2>
        <p className="text-xs text-muted-foreground">{hint}</p>
      </div>
      {payable && payment.invoice && <HostedPaymentDetails invoice={payment.invoice} t={invoiceT} />}
      {payable && linkRemaining !== null && <p className="text-xs text-muted-foreground" role="timer">{t.link_expires_in.replace("{time}", formatCountdown(linkRemaining))}</p>}
      <div className="space-y-2">
        {payable && paymentUrl && <a href={paymentUrl} target="_blank" rel="noopener noreferrer" className={primary}>{t.open_payment}</a>}
        {status === "approved" && <button type="button" onClick={onApproved} disabled={actionBusy} className={primary}>
          {actionBusy ? t.loading : payment.kind !== "balance" ? t.view_plan : payment.hasPlan ? t.renew_plan : t.choose_plan}
        </button>}
        {canCreate && <button type="button" onClick={onNewPayment} disabled={remaining > 0} className={payable ? secondary : primary}>{t.new_payment}</button>}
        {((inline && status === "cancelled") || status === "attention") && <Link href="/support?category=billing" className={secondary}>{t.support}</Link>}
      </div>
      {(status === "waiting" || canCreate) && remaining > 0 && <p className="text-xs text-muted-foreground" role="timer">{t.cooldown.replace("{seconds}", String(remaining))}</p>}
      {error && <p role="alert" className="text-xs text-accent-bright">{error}</p>}
    </div>
  );
}
