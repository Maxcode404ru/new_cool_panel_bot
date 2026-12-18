"use client";

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import type { HostedPaymentInvoice } from "@/lib/moxin-payment";
import { hostedPaymentQrSource } from "@/lib/moxin-payment";
import { hostedInvoiceAmount } from "@/lib/hosted-invoice-amount";
import type { Translations } from "@/lib/i18n";

interface HostedPaymentDetailsProps {
  invoice: HostedPaymentInvoice;
  t: Pick<Translations["balance"], "invoice_amount_label" | "payment_method_label" | "qr_checkout_alt">;
}

export function HostedPaymentDetails({ invoice, t }: HostedPaymentDetailsProps) {
  const qrSource = hostedPaymentQrSource(invoice.qr_data);
  const [generatedQr, setGeneratedQr] = useState<string | null>(null);

  useEffect(() => {
    if (qrSource || !invoice.payment_url) {
      setGeneratedQr(null);
      return;
    }
    let cancelled = false;
    QRCode.toDataURL(invoice.payment_url, { width: 256, margin: 1, color: { dark: "#000000", light: "#ffffff" } })
      .then((value) => { if (!cancelled) setGeneratedQr(value); })
      .catch(() => { if (!cancelled) setGeneratedQr(null); });
    return () => { cancelled = true; };
  }, [invoice.payment_url, qrSource]);

  const source = qrSource ?? generatedQr;
  const amount = hostedInvoiceAmount(invoice.display_amount, invoice.display_currency);
  return (
    <div className="space-y-2 text-center text-xs">
      {amount !== null && <p className="text-foreground">{t.invoice_amount_label}: <span className="font-semibold">{amount}</span></p>}
      {invoice.payment_method_label && (
        <p className="text-muted-foreground">{t.payment_method_label}: <span className="text-foreground">{invoice.payment_method_label}</span></p>
      )}
      {source && (
        <div className="mx-auto inline-block rounded-lg bg-white p-2">
          <img src={source} alt={t.qr_checkout_alt} width={160} height={160} className="h-40 w-40 object-contain" />
        </div>
      )}
    </div>
  );
}
