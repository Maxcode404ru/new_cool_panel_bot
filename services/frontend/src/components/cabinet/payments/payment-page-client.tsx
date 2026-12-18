"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AccessPerimeter } from "@/components/background/access-perimeter";
import { PaymentStatusContent, type PaymentStatusView } from "@/components/cabinet/payments/payment-status-content";
import { XMarkIcon } from "@/components/ui/xmark-icon";
import { cardVariants } from "@/components/ui/card";
import { getTranslations, type Locale } from "@/lib/i18n";
import type { PaymentDetail } from "@/lib/api";
import { isTerminalPaymentStatus, nextPaymentStatus, paymentLinkExpiresAt, countdownSeconds, PAYMENT_RECREATE_STORAGE_KEY } from "@/lib/payment-status";
import { paymentCheckDelaySeconds } from "@/lib/payment-check-delay";
import { claimProviderPayment, providerPaymentUrl, shouldOpenProviderPage } from "@/lib/payment-provider-link";
import { isPaymentStatusCheckSupported } from "@/lib/payment-page";
import { nextPaymentCheckReason, type PaymentCheckReasonKey } from "@/lib/payment-check-reason";
import { paymentMethodDisplayLabel } from "@/lib/payment-method-utils";

interface PaymentPageClientProps {
  payment: PaymentDetail;
  /** Canonical UUID from the page address; the only key for status checks. */
  paymentUuid: string;
  lang: Locale;
}

export function PaymentPageClient({ payment, paymentUuid, lang }: PaymentPageClientProps) {
  const router = useRouter();
  const translations = getTranslations(lang);
  const t = translations.payment_status;
  const [status, setStatus] = useState(() => nextPaymentStatus("waiting", payment.status));
  const [checkReasonKey, setCheckReasonKey] = useState<PaymentCheckReasonKey | null>(null);
  const [now, setNow] = useState(0);
  const [recreateAt, setRecreateAt] = useState(0);
  const expiresAt = useMemo(() => paymentLinkExpiresAt(payment.provider_expires_at), [payment.provider_expires_at]);
  const linkRemaining = expiresAt === null || now === 0 ? null : countdownSeconds(expiresAt, now);
  const remaining = now === 0 ? 0 : countdownSeconds(recreateAt, now);
  // Admins get the link from the API; owners only from this tab's creation response.
  const [storedPaymentUrl, setStoredPaymentUrl] = useState<string | null>(null);
  const paymentUrl = providerPaymentUrl(payment.payment_url) ?? storedPaymentUrl;
  const invoice = paymentUrl || payment.qr_data
    ? {
        payment_url: paymentUrl ?? "",
        // 2328pay has no payer amount until the coin is chosen, and the local
        // amount excludes the method markup, so nothing is estimated for it.
        display_amount: payment.provider === "2328pay" ? payment.display_amount : payment.display_amount ?? payment.amount,
        // `currency` is the backend display currency (RUB, USD, or a crypto asset).
        display_currency: payment.display_amount === null ? "RUB" : payment.currency,
        payment_method_label: paymentMethodDisplayLabel(payment.payment_method_display, payment.payment_method),
        qr_data: payment.qr_data,
        expires_at: payment.provider_expires_at,
      }
    : null;
  const statusView: PaymentStatusView = {
    kind: payment.kind,
    hasPlan: payment.has_plan,
    planName: payment.plan_name,
    invoice,
    status,
    checkReason: checkReasonKey ? t[checkReasonKey] : null,
  };

  useEffect(() => {
    const current = Date.now();
    setNow(current);
    try {
      const stored = Number(window.sessionStorage.getItem(PAYMENT_RECREATE_STORAGE_KEY));
      if (Number.isFinite(stored) && stored > current) setRecreateAt(stored);
    } catch {
      setRecreateAt(0);
    }
  }, [expiresAt]);

  useEffect(() => {
    let link: ReturnType<typeof claimProviderPayment>;
    try {
      link = claimProviderPayment(window.sessionStorage, paymentUuid);
    } catch {
      return;
    }
    setStoredPaymentUrl(link.url);
    // The server-rendered status decides: a paid or cancelled payment never opens the provider page.
    const initialStatus = nextPaymentStatus("waiting", payment.status);
    const linkExpired = expiresAt !== null && expiresAt <= Date.now();
    if (link.url && link.autoOpen && shouldOpenProviderPage(initialStatus, linkExpired)) {
      window.open(link.url, "_blank", "noopener,noreferrer");
    }
  }, [paymentUuid, payment.status, expiresAt]);

  useEffect(() => {
    const nextTick = Math.max(expiresAt ?? 0, recreateAt);
    if (nextTick <= Date.now()) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [expiresAt, recreateAt]);

  useEffect(() => {
    if (!isPaymentStatusCheckSupported(payment.provider) || isTerminalPaymentStatus(payment.status)) return;
    let cancelled = false;
    let timer: number | null = null;
    let controller: AbortController | null = null;

    async function check() {
      if (cancelled) return;
      let delay = 5;
      try {
        controller = new AbortController();
        const response = await fetch(`/api/cabinet/payments/${paymentUuid}/check`, {
          method: "POST",
          signal: controller.signal,
        });
        const body = await response.json();
        if (cancelled) return;
        if (response.ok && typeof body.status === "string") {
          setCheckReasonKey((current) => nextPaymentCheckReason(current, body.status, body.reason));
          setStatus((current) => nextPaymentStatus(current, body.status));
          if (isTerminalPaymentStatus(body.status)) {
            router.refresh();
            return;
          }
        }
        delay = paymentCheckDelaySeconds(response.status, body, response.headers.get("retry-after"));
      } catch {
        if (cancelled) return;
      }
      if (!cancelled) timer = window.setTimeout(check, delay * 1000);
    }

    void check();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
      controller?.abort();
    };
  }, [paymentUuid, payment.provider, payment.status, router]);

  function returnToBalance() {
    router.push("/balance");
  }

  function createNewPayment() {
    if (payment.kind === "balance") {
      router.push("/balance?new_payment=1");
      return;
    }
    if (payment.kind === "gift") {
      router.push("/subscription");
      return;
    }
    router.push(payment.has_plan ? "/subscription/manage?renew=1" : "/subscription");
  }

  function continueAfterPayment() {
    if (payment.kind === "gift") {
      router.push("/balance");
      return;
    }
    if (payment.kind !== "balance") {
      router.push("/subscription");
      return;
    }
    router.push(payment.has_plan ? "/subscription/manage?renew=1" : "/subscription/manage");
  }

  const border = status === "approved" ? "border-green-500" : status === "cancelled" ? "border-red-500" : status === "attention" ? "border-yellow-500" : "border-border";

  return (
    <div className="flex min-h-[calc(100vh-13.5rem)] w-full items-center justify-center lg:min-h-[calc(100vh-7.5rem)]">
      <section
        aria-labelledby="payment-status-title"
        className={cardVariants({ className: `relative w-full max-w-sm overflow-hidden bg-muted/95 p-6 shadow-2xl ${border}` })}
      >
        {(status === "waiting" || status === "processing") && <AccessPerimeter edge tone={status === "processing" ? "yellow" : "red"} />}
        <button
          type="button"
          onClick={returnToBalance}
          aria-label={t.close}
          className="absolute right-3 top-3 z-10 flex h-8 w-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:text-foreground"
        >
          <XMarkIcon />
        </button>
        <PaymentStatusContent
          payment={statusView}
          paymentUrl={paymentUrl}
          t={t}
          invoiceT={translations.balance}
          remaining={remaining}
          linkRemaining={linkRemaining}
          onNewPayment={createNewPayment}
          onApproved={continueAfterPayment}
          onRefunded={returnToBalance}
          actionBusy={false}
          error={null}
        />
      </section>
    </div>
  );
}
