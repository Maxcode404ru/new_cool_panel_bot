"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { rememberProviderPayment } from "@/lib/payment-provider-link";
import { paymentPagePath } from "@/lib/payment-page";

interface PaymentPageLinkProps {
  paymentUuid: string;
  /** Present only for a pending payment; /pay/{uuid} opens it in a new tab if the status is still pending. */
  paymentUrl: string | null;
  className: string;
  children: ReactNode;
}

export function PaymentPageLink({ paymentUuid, paymentUrl, className, children }: PaymentPageLinkProps) {
  function rememberLink() {
    if (!paymentUrl) return;
    try {
      rememberProviderPayment(window.sessionStorage, paymentUuid, paymentUrl);
    } catch {
      // The payment page still shows the QR code.
    }
  }

  return (
    <Link href={paymentPagePath(paymentUuid)} onClick={rememberLink} className={className}>
      {children}
    </Link>
  );
}
