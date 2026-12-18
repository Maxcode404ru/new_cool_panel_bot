"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { getTranslations, type Locale } from "@/lib/i18n";
import { invoiceRecreationSeconds, paymentCreationRetrySeconds, PAYMENT_RECREATE_STORAGE_KEY } from "@/lib/payment-status";
import { rememberProviderPayment } from "@/lib/payment-provider-link";
import { parsePaymentUuid, paymentPagePath } from "@/lib/payment-page";

interface PaymentFlow {
  remaining: number;
  /** Throws when the response has no valid `payment_uuid`; callers show their creation error. */
  start: (response: PaymentCreationResponse) => void;
  recordLimit: (response: Response, body: unknown) => string | null;
}

interface PaymentCreationResponse {
  payment_uuid?: unknown;
  recreate_after_seconds?: unknown;
  payment_url?: unknown;
}

const Context = createContext<PaymentFlow | null>(null);

export function usePaymentFlow() {
  const flow = useContext(Context);
  if (!flow) throw new Error("PaymentFlowProvider is required");
  return flow;
}

export function PaymentFlowProvider({ children, lang }: { children: ReactNode; lang: Locale }) {
  const router = useRouter();
  const statusT = getTranslations(lang).payment_status;
  const [recreateAt, setRecreateAt] = useState(0);
  const [now, setNow] = useState(0);

  useEffect(() => {
    let stored = 0;
    try {
      stored = Number(window.sessionStorage.getItem(PAYMENT_RECREATE_STORAGE_KEY));
    } catch {
      stored = 0;
    }
    if (Number.isFinite(stored) && stored > Date.now()) setRecreateAt(stored);
    setNow(Date.now());
  }, []);

  useEffect(() => {
    if (!recreateAt || recreateAt <= Date.now()) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [recreateAt]);

  const remaining = Math.max(0, Math.ceil((recreateAt - now) / 1000));

  function setCooldown(seconds: number) {
    const expiresAt = Date.now() + seconds * 1000;
    setNow(Date.now());
    setRecreateAt(expiresAt);
    try {
      window.sessionStorage.setItem(PAYMENT_RECREATE_STORAGE_KEY, String(expiresAt));
    } catch {
      return;
    }
  }

  function start(response: PaymentCreationResponse) {
    // The invoice exists even without a page address, so the cooldown applies first.
    setCooldown(invoiceRecreationSeconds(response));
    const paymentUuid = parsePaymentUuid(response.payment_uuid);
    if (!paymentUuid) throw new Error("invalid payment response");
    try {
      // /pay/{uuid} opens it in a new tab while the invoice is still unpaid.
      rememberProviderPayment(window.sessionStorage, paymentUuid, response.payment_url);
    } catch {
      // Without storage the payment page still shows the QR code.
    }
    router.push(paymentPagePath(paymentUuid));
  }

  function recordLimit(response: Response, body: unknown): string | null {
    if (response.status !== 429) return null;
    const seconds = paymentCreationRetrySeconds(body, response.headers.get("retry-after"));
    if (seconds === null) return null;
    setCooldown(seconds);
    return statusT.cooldown.replace("{seconds}", String(seconds));
  }

  return <Context.Provider value={{ remaining, start, recordLimit }}>{children}</Context.Provider>;
}
