"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { LifeBuoy } from "lucide-react";
import { formatCurrency } from "@/lib/format";
import { usePaymentFlow } from "@/components/cabinet/payments/payment-flow-provider";
import { TopupMethodModal } from "@/components/cabinet/balance/topup-method-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { getTranslations, type Translations, type Locale } from "@/lib/i18n";
import type { CabinetSubscription, PublicPaymentMethod, PublicPaymentMethodOption } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { currentPlanLabel, subscriptionFreeze } from "@/lib/subscription-display";
import { paymentErrorMessage } from "@/lib/payment-errors";
import {
  filterPaymentMethodsForScenario,
  paymentResponseMatchesProvider,
  planTopupDispatch,
  type InvoiceDispatchPlan,
} from "@/lib/payment-dispatch";

interface TopupCardProps {
  balance: string;
  subscription: CabinetSubscription | null;
  paymentMethods: PublicPaymentMethod[] | null;
  t: Translations["balance"];
  lang: Locale;
  usdRubRate: string | null;
  initialAmount?: string;
  autoOpen?: boolean;
}

type Step = "choose_method" | "creating" | "stars_pending";

const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;

export function TopupCard({ balance, subscription, paymentMethods, t, lang, usdRubRate, initialAmount, autoOpen = false }: TopupCardProps) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("choose_method");
  const [methodModalOpen, setMethodModalOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const flow = usePaymentFlow();
  const statusT = getTranslations(lang).payment_status;
  useEffect(() => {
    if (!autoOpen) return;
    setMethodModalOpen(true);
    const url = new URL(window.location.href);
    url.searchParams.delete("new_payment");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  }, [autoOpen]);

  const balanceAmount = parseFloat(balance) || 0;
  const renewalPrice = (() => {
    if (subscription?.subscription_status !== "active") return null;
    const planPrice = Number.parseFloat(subscription.renewal_plan_price ?? "");
    const deviceAddonPrice = Number.parseFloat(subscription.renewal_device_addon_price ?? "");
    if (Number.isFinite(planPrice) && Number.isFinite(deviceAddonPrice)) return planPrice + deviceAddonPrice;
    const totalPrice = Number.parseFloat(subscription.renewal_price ?? "");
    return Number.isFinite(totalPrice) ? totalPrice : null;
  })();
  const recommendedTopup = renewalPrice !== null ? Math.max(0, renewalPrice - balanceAmount) : null;
  const planLabel = currentPlanLabel(subscription);
  const freeze = subscriptionFreeze(subscription);

  const topupMethods = filterPaymentMethodsForScenario(paymentMethods, "topup");
  const siteMethods = topupMethods.filter((m) => m.provider !== "stars");
  const starsMethod = topupMethods.find((m) => m.provider === "stars");
  const gridMethods = BOT_USERNAME && starsMethod ? [...siteMethods, starsMethod] : siteMethods;

  function openStarsDeepLink(wholeRubAmount: number) {
    if (!BOT_USERNAME) return;
    window.open(`https://t.me/${BOT_USERNAME}?start=topup_${wholeRubAmount}`, "_blank", "noopener,noreferrer");
  }

  async function createTopup(plan: InvoiceDispatchPlan) {
    setStep("creating");
    setError(null);
    try {
      const res = await fetch(plan.route, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(plan.body),
      });
      const data = await res.json();
      if (!res.ok) {
        flow.recordLimit(res, data);
        setError(paymentErrorMessage(res.status, data.detail, t.topup_error, t, data.error_number));
        setStep("choose_method");
        return;
      }
      if (!paymentResponseMatchesProvider(data, plan.provider)) {
        setError(t.topup_error);
        setStep("choose_method");
        return;
      }
      flow.start(data);
    } catch {
      setError(t.topup_error);
      setStep("choose_method");
    }
  }

  function handleModalSubmit(method: PublicPaymentMethod, value: number, option: PublicPaymentMethodOption | null) {
    if (flow.remaining > 0) { setError(t.payment_cooldown_error); return; }
    setError(null);
    setMethodModalOpen(false);
    const plan = planTopupDispatch({ catalog: paymentMethods, method, option, amount: value });
    if (!plan) {
      setError(t.payment_disabled_error);
      setStep("choose_method");
      return;
    }
    if (plan.kind === "stars") {
      openStarsDeepLink(Math.round(value));
      setStep("stars_pending");
      return;
    }
    void createTopup(plan);
  }

  return (
    <Card className="flex flex-col h-full">
      <h2 className="text-base font-semibold mb-4">{t.topup_heading}</h2>

      <div className="space-y-1.5 text-sm mb-4 min-h-12">
        <div className="flex justify-between">
          <span className="text-muted-foreground">{t.current_balance_label}</span>
          <span className="font-semibold">{formatCurrency(balance, lang, usdRubRate)}</span>
        </div>
        {subscription && planLabel && (
          <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
            <span className="text-muted-foreground">{t.current_plan_label}</span>
            <div className="flex w-full min-w-0 flex-wrap items-center justify-start gap-x-1.5 gap-y-1 text-left leading-none sm:w-auto sm:justify-end sm:text-right">
              <PlanName
                name={planLabel}
                planId={subscription.current_plan_id}
                iconRevision={subscription.current_plan_icon_revision}
                className="max-w-full min-w-0 font-semibold"
              />
              {renewalPrice !== null && (
                <span className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap">
                  <span className="text-muted-foreground">—</span>
                  <span className="font-semibold">{formatCurrency(renewalPrice, lang, usdRubRate)}</span>
                  {subscription.renewal_duration_days ? (
                    <span>
                      / {subscription.renewal_duration_days} {t.days_label}
                    </span>
                  ) : null}
                </span>
              )}
            </div>
          </div>
        )}
        {freeze && (
          <p role="note" className="pt-1 text-xs text-amber-500">
            {t.paused_notice.replace("{days}", String(freeze.remainingDays))}
          </p>
        )}
      </div>

      {step === "choose_method" && (
        gridMethods.length === 0 ? (
          <p role="status" className="text-xs text-muted-foreground text-center">{t.payment_methods_empty}</p>
        ) : (
          <button
            type="button"
            onClick={() => setMethodModalOpen(true)}
            disabled={flow.remaining > 0}
            className={buttonVariants({ variant: "primary", className: "w-full" })}
          >
            {t.topup_button}
          </button>
        )
      )}

      <ModalPresence>
        {methodModalOpen && gridMethods.length > 0 && (
          <TopupMethodModal
            methods={gridMethods}
            balance={balance}
            lang={lang}
            usdRubRate={usdRubRate}
            t={t}
            initialAmount={initialAmount}
            recommendedTopup={recommendedTopup}
            onSubmit={handleModalSubmit}
            onClose={() => setMethodModalOpen(false)}
          />
        )}
      </ModalPresence>

      {step === "creating" && <p className="text-xs text-muted-foreground text-center">{t.topup_creating}</p>}

      {flow.remaining > 0 && <p className="mt-2 text-xs text-muted-foreground text-center" role="timer">{statusT.cooldown.replace("{seconds}", String(flow.remaining))}</p>}

      {step === "stars_pending" && (
        <div className="text-center space-y-2">
          <p className="text-xs text-foreground">{t.stars_pending_heading}</p>
          <p className="text-xs text-muted-foreground">{t.stars_pending_hint}</p>
          <button
            type="button"
            onClick={() => router.refresh()}
            className={buttonVariants({ variant: "secondary", className: "w-full" })}
          >
            {t.refresh_button}
          </button>
        </div>
      )}

      {error && <p className="text-xs text-accent-bright text-center mt-2">{error}</p>}

      <div className="mt-auto pt-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs">
          <LifeBuoy size={16} className="shrink-0 mt-0.5 text-accent-bright" />
          <p className="text-foreground">
            {t.support_hint_prefix}{" "}
            <Link href="/support?category=billing" className="text-accent-bright hover:opacity-80 underline font-medium">
              {t.support_hint_link}
            </Link>
          </p>
        </div>
      </div>
    </Card>
  );
}
