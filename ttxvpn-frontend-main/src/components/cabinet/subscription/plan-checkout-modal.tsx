"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, LoaderCircle } from "lucide-react";
import { formatCurrency } from "@/lib/format";
import { usePaymentFlow } from "@/components/cabinet/payments/payment-flow-provider";
import { PLATEGA_METHOD_IDS, publicPaymentMethodLabel } from "@/lib/payment-method-utils";
import { PaymentMethodGrid } from "@/components/cabinet/payment-method-grid";
import { PaymentMethodList } from "@/components/cabinet/payment-method-list";
import { getTranslations, type Translations, type Locale } from "@/lib/i18n";
import type { CabinetPlan, CabinetTelegramCommunityOfferStatus, PromoApplyResult, PublicPaymentMethod, PublicPaymentMethodOption, SubscriptionQuote, ShortfallTopupResponse } from "@/lib/api";
import { PlanDiscountBadge } from "@/components/cabinet/subscription/plan-discount-badge";
import { effectivePlanDiscountPercent } from "@/lib/plan-discount";
import { AnimatedCurrency, AnimatedInteger, CheckoutSkeleton } from "@/components/cabinet/subscription/checkout-primitives";
import { clampAddonQuantity, maxAddonQuantity, periodSavings, quoteCheckoutDiscount } from "@/lib/subscription-checkout";
import { useSubscriptionQuote } from "@/hooks/use-subscription-quote";
import { buttonVariants, quantityStepperButtonClass } from "@/components/ui/button-variants";
import { Modal } from "@/components/ui/modal";
import { Presence, Reveal } from "@/components/ui/presence";
import { FADE_HIDDEN, FADE_VISIBLE, SKELETON_FADE_TRANSITION, SWAP_TRANSITION } from "@/lib/motion";
import { groupPaymentMethodOptions, selectedHeleketCoin } from "@/lib/payment-method-options";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { isMoxinMethodKey } from "@/lib/moxin-payment";
import { PAYMENT2328_METHOD_KEY } from "@/lib/2328pay-payment";
import { isCisPayMethodKey } from "@/lib/cispay-payment";
import { paymentErrorMessage } from "@/lib/payment-errors";

// device_addon_quantity error codes shared with DeviceManagementPanel's error map.
const ADDON_ERROR_KEYS = {
  device_addon_unavailable: "addon_unavailable",
  device_limit_max_exceeded: "addon_at_max",
} as const;

interface PlanCheckoutModalProps {
  plan: CabinetPlan;
  basePlan: CabinetPlan | null;
  balance: string;
  paymentMethods: PublicPaymentMethod[];
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
  initialPeriodId?: number | null;
  initialAddonQuantity?: number;
  carriedAddonQuantity?: number;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
  onClose: () => void;
}

type Step =
  | "choose_period"
  | "choose_method"
  | "choose_option"
  | "choose_shortfall_method"
  | "choose_shortfall_option"
  | "creating"
  | "stars_pending"
  | "completed";

const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;

export function PlanCheckoutModal({
  plan,
  basePlan,
  balance,
  paymentMethods,
  t,
  lang,
  usdRubRate,
  initialPeriodId,
  initialAddonQuantity,
  carriedAddonQuantity = 0,
  communityOffer,
  telegramId,
  onClose,
}: PlanCheckoutModalProps) {
  const router = useRouter();
  const [periodId, setPeriodId] = useState<number | null>(initialPeriodId ?? plan.periods[0]?.id ?? null);
  const carriedAddonSlots = Number.isFinite(carriedAddonQuantity)
    ? Math.max(0, Math.floor(carriedAddonQuantity))
    : 0;
  const [addonQuantity, setAddonQuantity] = useState(() => clampAddonQuantity(plan, initialAddonQuantity, carriedAddonSlots));
  const [step, setStep] = useState<Step>("choose_period");
  const [error, setError] = useState<string | null>(null);
  const [promoCode, setPromoCode] = useState("");
  const [promoCheckedCode, setPromoCheckedCode] = useState<string | null>(null);
  const [promoAppliedCode, setPromoAppliedCode] = useState<string | null>(null);
  const [promoApplying, setPromoApplying] = useState(false);
  const [promoFeedback, setPromoFeedback] = useState<{ type: "success" | "invalid" | "error"; message: string } | null>(null);
  const [pendingMethod, setPendingMethod] = useState<PublicPaymentMethod | null>(null);
  const flow = usePaymentFlow();
  const statusT = getTranslations(lang).payment_status;

  const busy = step === "creating";

  const selectedPeriod = plan.periods.find((p) => p.id === periodId) ?? plan.periods[0] ?? null;
  const baseSelectedPeriod = basePlan?.periods.find((p) => p.id === selectedPeriod?.id) ?? null;

  const {
    quote,
    loading: quoteLoading,
    initialLoading: quoteInitialLoading,
    error: quoteError,
    retry: retryQuote,
  } = useSubscriptionQuote({
    planId: plan.id,
    periodId: selectedPeriod?.id ?? null,
    addonQuantity,
    enabled: plan.periods.length > 0,
    resolveError: (code) => code === "community_membership_unavailable"
      ? t.community_membership_unavailable
      : (code && code in ADDON_ERROR_KEYS ? t[ADDON_ERROR_KEYS[code as keyof typeof ADDON_ERROR_KEYS]] : t.quote_error),
    onQuantityRejected: setAddonQuantity,
  });

  const balanceAmount = parseFloat(balance);
  const periodPrice = selectedPeriod ? parseFloat(selectedPeriod.price) : 0;
  const totalPrice = quote ? parseFloat(quote.total) : periodPrice;
  const discountPercent = effectivePlanDiscountPercent(plan, selectedPeriod?.id ?? null, communityOffer, telegramId);
  const checkoutDiscountValue = quote
    ? quoteCheckoutDiscount(quote, baseSelectedPeriod?.price, discountPercent)
    : null;
  const maxAddon = maxAddonQuantity(plan, carriedAddonSlots);
  const totalDeviceLimit = plan.device_limit + carriedAddonSlots + addonQuantity;
  const addonAtLimit = plan.device_limit_max !== null && totalDeviceLimit >= plan.device_limit_max;
  const convertedPlanDays = quote?.mode === "switch" && Number.isFinite(quote.converted_days) ? Math.max(0, Math.floor(quote.converted_days ?? 0)) : 0;
  const basePeriod = plan.periods.reduce<CabinetPlan["periods"][number] | null>((current, period) => {
    if (!current || period.duration_days < current.duration_days) return period;
    return current;
  }, null);
  const hasEnoughBalance = !Number.isNaN(balanceAmount) && balanceAmount >= totalPrice;
  const shortfall = Math.max(0, totalPrice - (Number.isNaN(balanceAmount) ? 0 : balanceAmount));
  const normalizedPromoCode = promoCode.trim().toUpperCase();
  const promoApplied = Boolean(normalizedPromoCode && normalizedPromoCode === promoAppliedCode);
  const promoInputDisabled = promoApplying || promoFeedback?.type === "invalid" || promoFeedback?.type === "error";

  useEffect(() => {
    if (!promoFeedback) return;
    const duration = promoFeedback.type === "success" ? 2000 : 3000;
    const timer = window.setTimeout(() => setPromoFeedback(null), duration);
    return () => window.clearTimeout(timer);
  }, [promoFeedback]);

  const siteMethods = paymentMethods.filter((m) => m.provider !== "stars");
  const starsMethod = carriedAddonSlots + addonQuantity === 0 ? paymentMethods.find((m) => m.provider === "stars") : undefined;
  const gridMethods = BOT_USERNAME && starsMethod ? [...siteMethods, starsMethod] : siteMethods;

  function methodLabel(m: PublicPaymentMethod): string {
    return publicPaymentMethodLabel(m, lang);
  }

  function resolveMethod(list: PublicPaymentMethod[], key: string): PublicPaymentMethod | undefined {
    return list.find((m) => `${m.provider}-${m.method_key}` === key);
  }

  function openStarsDeepLink() {
    if (!selectedPeriod || !BOT_USERNAME) return;
    window.open(
      `https://t.me/${BOT_USERNAME}?start=pay_${plan.id}_${selectedPeriod.id}`,
      "_blank",
      "noopener,noreferrer"
    );
  }

  async function activatePromoCode(code: string) {
    if (!code || promoApplying) return;
    setPromoApplying(true);
    setPromoFeedback(null);
    try {
      const res = await fetch("/api/cabinet/promo/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      });
      const result = await res.json().catch(() => null) as PromoApplyResult | null;
      if (!res.ok || !result || typeof result !== "object" || !("status" in result)) {
        setPromoFeedback({ type: "error", message: t.promo_apply_error });
        return;
      }

      setPromoCheckedCode(code);
      if (result.status === "success") {
        setPromoAppliedCode(code);
        setPromoFeedback({ type: "success", message: t.promo_applied });
        retryQuote();
        router.refresh();
        return;
      }

      setPromoFeedback({
        type: "invalid",
        message: result.status === "ineligible" ? t.promo_ineligible : t.promo_invalid,
      });
    } catch {
      setPromoFeedback({ type: "error", message: t.promo_apply_error });
    } finally {
      setPromoApplying(false);
    }
  }

  function handlePayClick() {
    if (normalizedPromoCode && promoFeedback?.type === "error" && normalizedPromoCode !== promoCheckedCode) return;
    if (normalizedPromoCode && normalizedPromoCode !== promoCheckedCode) {
      void activatePromoCode(normalizedPromoCode);
      return;
    }
    setStep("choose_method");
  }

  async function handlePurchaseResponse(res: Response) {
    const data = await res.json();
    if (!res.ok) {
      flow.recordLimit(res, data);
      setError(paymentErrorMessage(res.status, data.detail, t.purchase_error, t, data.error_number));
      setStep("choose_method");
      return;
    }
    flow.start(data);
    onClose();
  }

  async function submitPurchase(method: PublicPaymentMethod, option: PublicPaymentMethodOption | null) {
    if (!selectedPeriod) return;
    if (flow.remaining > 0) { setError(t.payment_cooldown_error); return; }
    setStep("creating");
    setError(null);
    try {
      if (method.provider === "moxin") {
        if (!isMoxinMethodKey(method.method_key)) throw new Error("invalid method");
        const res = await fetch("/api/cabinet/subscription/purchase/moxin", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, method_key: method.method_key, device_addon_quantity: addonQuantity }),
        });
        await handlePurchaseResponse(res);
        return;
      }
      if (method.provider === "2328pay") {
        if (method.method_key !== PAYMENT2328_METHOD_KEY) throw new Error("invalid method");
        const res = await fetch("/api/cabinet/subscription/purchase/2328pay", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, device_addon_quantity: addonQuantity }),
        });
        await handlePurchaseResponse(res);
        return;
      }
      if (method.provider === "cispay") {
        if (!isCisPayMethodKey(method.method_key)) throw new Error("invalid method");
        const res = await fetch("/api/cabinet/subscription/purchase/cispay", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, payment_method: method.method_key, device_addon_quantity: addonQuantity }),
        });
        await handlePurchaseResponse(res);
        return;
      }
      if (method.provider === "heleket") {
        const currency = selectedHeleketCoin(method.options, option) ?? "USDT";
        const res = await fetch("/api/cabinet/subscription/purchase/heleket", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, currency, device_addon_quantity: addonQuantity }),
        });
        await handlePurchaseResponse(res);
        return;
      }
      const res = await fetch("/api/cabinet/subscription/purchase/platega", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plan_id: plan.id,
          period_id: selectedPeriod.id,
          method_id: PLATEGA_METHOD_IDS[method.method_key],
          device_addon_quantity: addonQuantity,
        }),
      });
      await handlePurchaseResponse(res);
    } catch {
      setError(t.purchase_error);
      setStep("choose_method");
    }
  }

  async function submitShortfallTopup(method: PublicPaymentMethod, option: PublicPaymentMethodOption | null) {
    if (!selectedPeriod) return;
    if (flow.remaining > 0) { setError(t.payment_cooldown_error); return; }
    setStep("creating");
    setError(null);
    try {
      const paymentCurrency = method.provider === "heleket" ? selectedHeleketCoin(method.options, option) : null;
      const res = await fetch("/api/cabinet/subscription/purchase/topup-shortfall", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          plan_id: plan.id,
          period_id: selectedPeriod.id,
          payment_method: method.method_key,
          payment_provider: method.provider,
          ...(paymentCurrency ? { payment_currency: paymentCurrency } : {}),
          device_addon_quantity: addonQuantity,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        flow.recordLimit(res, data);
        setError(paymentErrorMessage(res.status, data.detail, t.purchase_error, t, data.error_number));
        setStep("choose_shortfall_method");
        return;
      }
      const result = data as ShortfallTopupResponse;
      if (!Number.isSafeInteger(result.payment_id) || result.payment_id <= 0 || result.provider !== method.provider) throw new Error("invalid payment response");
      flow.start(data);
      onClose();
    } catch {
      setError(t.purchase_error);
      setStep("choose_shortfall_method");
    }
  }

  async function handleBalancePurchase() {
    if (!selectedPeriod) return;
    setStep("creating");
    setError(null);
    try {
      const res = await fetch("/api/cabinet/subscription/purchase/balance", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, device_addon_quantity: addonQuantity }),
      });
      if (res.status === 402) {
        setStep("choose_period");
        retryQuote();
        return;
      }
      const data = await res.json().catch(() => null) as { detail?: unknown } | null;
      if (!res.ok) {
        setError(paymentErrorMessage(res.status, data?.detail, t.purchase_error, t, (data as { error_number?: unknown } | null)?.error_number));
        setStep("choose_method");
        return;
      }
      setStep("completed");
      router.refresh();
    } catch {
      setError(t.purchase_error);
      setStep("choose_method");
    }
  }

  function handleChooseMethodKey(key: string) {
    const method = resolveMethod(gridMethods, key);
    if (!method) return;
    if (method.provider === "stars") {
      openStarsDeepLink();
      setStep("stars_pending");
      return;
    }
    if (method.provider === "heleket" && groupPaymentMethodOptions(method.options).length > 1) {
      setPendingMethod(method);
      setStep("choose_option");
      return;
    }
    submitPurchase(method, method.provider === "heleket"
      ? groupPaymentMethodOptions(method.options)[0]?.representative ?? null
      : method.options[0] ?? null);
  }

  function handleChooseShortfallMethodKey(key: string) {
    const method = resolveMethod(siteMethods, key);
    if (!method) return;
    if (method.provider === "heleket" && groupPaymentMethodOptions(method.options).length > 1) {
      setPendingMethod(method);
      setStep("choose_shortfall_option");
      return;
    }
    submitShortfallTopup(method, method.provider === "heleket"
      ? groupPaymentMethodOptions(method.options)[0]?.representative ?? null
      : method.options[0] ?? null);
  }

  return (
    <Modal onClose={onClose} closeLabel={t.checkout_modal_close_button} dismissible={!busy} labelledBy="checkout-modal-title">
    <div className="mb-4 flex min-w-0 items-center justify-between gap-2 pr-8">
      <h2 id="checkout-modal-title" className="min-w-0 text-base font-semibold">
        <PlanName name={plan.display_name ?? plan.name} planId={plan.id} iconRevision={plan.icon_revision} />
      </h2>
      <PlanDiscountBadge percent={effectivePlanDiscountPercent(plan, selectedPeriod?.id ?? null, communityOffer, telegramId)} label={t.period_discount} />
    </div>

    {step === "choose_period" && (
      <Presence mode="wait" initial={false}>
        {quoteInitialLoading ? (
          <Reveal key="checkout-skeleton" from={FADE_HIDDEN} to={FADE_VISIBLE} transition={SKELETON_FADE_TRANSITION}>
            <CheckoutSkeleton periodCount={plan.periods.length} />
          </Reveal>
        ) : (
          <Reveal key="checkout-content" from={FADE_HIDDEN} to={FADE_VISIBLE} transition={SWAP_TRANSITION}>
      <div className="space-y-3">
        {plan.periods.length > 1 && (
          <div>
            <label className="mb-1.5 block text-xs text-muted-foreground">{t.period_label}</label>
            <div className="space-y-2">
              {plan.periods.map((period) => {
                const active = period.id === selectedPeriod?.id;
                const savings = periodSavings(period, basePeriod);
                return (
                  <button
                    key={period.id}
                    type="button"
                    onClick={() => setPeriodId(period.id)}
                    className={`w-full flex items-center justify-between gap-3 rounded-lg border px-4 py-3 transition-colors ${
                      active
                        ? "border-accent-mid bg-muted text-foreground"
                        : "border-border text-muted-foreground hover:bg-muted"
                    }`}
                  >
                    <span className="text-sm font-medium">{period.duration_days} {t.countdown_day}</span>
                    <span className="flex min-w-0 flex-col items-end gap-0.5 text-right">
                      <span className={`text-base font-semibold ${active ? "text-accent-bright" : "text-foreground"}`}>
                        {formatCurrency(period.price, lang, usdRubRate)}
                      </span>
                      {savings && (
                        <span className="text-[11px] font-medium text-green-500">
                          {t.period_saving
                            .replace("{percent}", String(savings.percent))
                            .replace("{amount}", formatCurrency(savings.amount, lang, usdRubRate))}
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="flex items-center justify-between gap-3">
          <span className="text-xs text-muted-foreground">{t.addon_quantity_label}</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setAddonQuantity((q) => Math.max(0, q - 1))}
              disabled={addonQuantity === 0}
              className={quantityStepperButtonClass}
            >
              −
            </button>
            <AnimatedInteger value={totalDeviceLimit} className="w-6 text-center text-sm font-medium" />
            <button
              type="button"
              onClick={() => setAddonQuantity((q) => Math.min(maxAddon, q + 1))}
              disabled={addonAtLimit}
              className={quantityStepperButtonClass}
            >
              +
            </button>
          </div>
        </div>
        <div className="space-y-1">
          <label htmlFor="checkout-promo-code" className="text-xs text-muted-foreground block mb-1.5">
            {t.promo_code_label}
          </label>
          <div className="flex min-w-0">
            <input
              id="checkout-promo-code"
              type="text"
              autoComplete="off"
              value={promoCode}
              onChange={(event) => {
                setPromoCode(event.target.value);
                setPromoCheckedCode(null);
                setPromoFeedback(null);
              }}
              placeholder={t.promo_code_placeholder}
              disabled={promoInputDisabled}
              aria-invalid={promoFeedback?.type === "invalid" || promoFeedback?.type === "error"}
              aria-describedby={promoFeedback ? "checkout-promo-feedback" : undefined}
              className={`min-w-0 flex-1 bg-background/60 border rounded-l-md px-3 py-2 text-sm focus:outline-hidden disabled:opacity-50 ${
                promoFeedback?.type === "invalid" || promoFeedback?.type === "error"
                  ? "border-accent-bright focus:border-accent-bright"
                  : promoApplied
                    ? "border-green-500/60 focus:border-green-500"
                    : "border-border focus:border-accent-mid"
              }`}
            />
            <button
              type="button"
              aria-label={promoApplied ? t.promo_applied : t.promo_apply_button}
              title={promoApplied ? t.promo_applied : t.promo_apply_button}
              onClick={() => void activatePromoCode(normalizedPromoCode)}
              disabled={!normalizedPromoCode || promoInputDisabled || promoApplied}
              className={buttonVariants({
                variant: "secondary",
                size: "sm",
                className: `shrink-0 rounded-l-none rounded-r-md border-l-0 px-3 ${
                  promoFeedback?.type === "invalid" || promoFeedback?.type === "error"
                    ? "border-accent-bright text-accent-bright"
                    : promoApplied
                      ? "border-green-500/60 text-green-500"
                      : "text-muted-foreground hover:text-foreground"
                }`,
              })}
            >
              {promoApplying ? <LoaderCircle size={18} className="animate-spin motion-reduce:animate-none" /> : <Check size={18} aria-hidden="true" />}
            </button>
          </div>
          {promoFeedback && (
            <p
              id="checkout-promo-feedback"
              role={promoFeedback.type === "success" ? "status" : "alert"}
              className={`text-xs ${promoFeedback.type === "success" ? "text-green-500" : "text-accent-bright"}`}
            >
              {promoFeedback.message}
            </p>
          )}
        </div>
        {quoteError && (
          <div className="space-y-2">
            <p className="text-xs text-accent-bright" role="alert">{quoteError}</p>
            {quoteError !== t.community_membership_unavailable && (
              <button type="button" onClick={retryQuote} disabled={quoteLoading} className={buttonVariants({ variant: "secondary", size: "xs" })}>
                {t.quote_retry_button}
              </button>
            )}
          </div>
        )}

        {quote && (
          <div className="text-xs text-muted-foreground space-y-1 pt-1 border-t border-border/60">
            <div className="flex justify-between pt-1">
              <span>{t.quote_plan_price_label}</span>
              <AnimatedCurrency value={parseFloat(quote.plan_price)} lang={lang} usdRubRate={usdRubRate} className="text-foreground" />
            </div>
            {checkoutDiscountValue && (
              <div className="flex justify-between text-green-500">
                <span>{t.quote_discount_label.replace("{percent}", String(checkoutDiscountValue.percent))}</span>
                <span>−{formatCurrency(checkoutDiscountValue.amount, lang, usdRubRate)}</span>
              </div>
            )}
            <div className="flex justify-between">
              <span>{t.quote_addon_price_label}</span>
              <AnimatedCurrency value={parseFloat(quote.explicit_addon_price)} lang={lang} usdRubRate={usdRubRate} className="text-foreground" />
            </div>
            {parseFloat(quote.auto_renew_addon_price) > 0 && (
              <div className="flex justify-between">
                <span>{t.quote_auto_renew_addon_label}</span>
                <AnimatedCurrency value={parseFloat(quote.auto_renew_addon_price)} lang={lang} usdRubRate={usdRubRate} className="text-foreground" />
              </div>
            )}
            {parseFloat(quote.switch_addon_surcharge) > 0 && (
              <div className="flex justify-between">
                <span>{t.quote_switch_surcharge_label}</span>
                <AnimatedCurrency value={parseFloat(quote.switch_addon_surcharge)} lang={lang} usdRubRate={usdRubRate} className="text-foreground" />
              </div>
            )}
            <div className="flex justify-between font-medium text-foreground">
              <span>{t.quote_total_label}</span>
              <AnimatedCurrency value={parseFloat(quote.total)} lang={lang} usdRubRate={usdRubRate} />
            </div>
          </div>
        )}

        {convertedPlanDays > 0 && (
          <div className="rounded-lg border border-accent-mid/40 bg-accent/10 px-3 py-2 text-xs text-foreground">
            {t.plan_switch_days_notice.replace("{days}", String(convertedPlanDays))}
          </div>
        )}

        <button
          type="button"
          onClick={handlePayClick}
          disabled={!selectedPeriod || !quote || quoteLoading || promoApplying}
          className={buttonVariants({ variant: "primary", className: "w-full" })}
        >
          {selectedPeriod ? (
            <>
              {t.pay_button_prefix}{" "}
              <AnimatedCurrency
                value={Number.isFinite(totalPrice) ? totalPrice : 0}
                lang={lang}
                usdRubRate={usdRubRate}
              />{" "}
              {t.pay_for_days_suffix} {selectedPeriod.duration_days} {t.countdown_day}
            </>
          ) : (
            t.plan_choose
          )}
        </button>
      </div>
          </Reveal>
        )}
      </Presence>
    )}

    {step === "choose_method" && (
      <div>
        <button
          type="button"
          onClick={hasEnoughBalance ? handleBalancePurchase : () => setStep("choose_shortfall_method")}
          className="w-full flex items-center justify-between gap-2 px-3 py-2 mb-3 rounded-md text-xs border border-border hover:bg-muted transition-colors"
        >
          <span>{hasEnoughBalance ? t.balance_method_label : t.balance_topup_and_pay_label}</span>
          <span className="text-muted-foreground">{formatCurrency(balanceAmount || 0, lang, usdRubRate)}</span>
        </button>
        {!hasEnoughBalance && (
          <p className="text-xs text-accent-bright mb-3">
            {t.balance_insufficient}: {formatCurrency(balanceAmount || 0, lang, usdRubRate)} {t.balance_of}{" "}
            {formatCurrency(totalPrice, lang, usdRubRate)}
          </p>
        )}
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_method_heading}</label>
        <PaymentMethodList
          items={gridMethods.map((m) => ({
            key: `${m.provider}-${m.method_key}`,
            label: methodLabel(m),
            minAmountRub: m.min_amount_rub,
            provider: m.provider,
            methodKey: m.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
          minAmountPrefix={t.min_amount_prefix}
          onSelect={handleChooseMethodKey}
        />
        <button
          type="button"
          onClick={() => setStep("choose_period")}
          className="mt-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}

    {step === "choose_option" && pendingMethod && (
      <div>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_currency_heading}</label>
        <PaymentMethodGrid
          items={groupPaymentMethodOptions(pendingMethod.options).map((group) => ({
            key: group.coin,
            label: group.coin,
            minAmountRub: group.minAmountRub,
            provider: pendingMethod.provider,
            methodKey: pendingMethod.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
          minAmountPrefix={t.min_amount_prefix}
          onSelect={(key) => {
            const group = groupPaymentMethodOptions(pendingMethod.options).find((item) => item.coin === key);
            if (group) submitPurchase(pendingMethod, group.representative);
          }}
        />
        <button
          type="button"
          onClick={() => setStep("choose_method")}
          className="mt-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}

    {step === "choose_shortfall_method" && (
      <div>
        <p className="text-xs text-foreground mb-3">
          {t.shortfall_intro_prefix} <span className="font-semibold">{formatCurrency(shortfall, lang, usdRubRate)}</span>
        </p>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_method_heading}</label>
        <PaymentMethodList
          items={siteMethods.map((m) => ({
            key: `${m.provider}-${m.method_key}`,
            label: methodLabel(m),
            minAmountRub: m.min_amount_rub,
            note: m.min_amount_rub > shortfall ? `${t.shortfall_min_notice_prefix} ${formatCurrency(m.min_amount_rub, lang, usdRubRate)}` : undefined,
            provider: m.provider,
            methodKey: m.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
          minAmountPrefix={t.min_amount_prefix}
          onSelect={handleChooseShortfallMethodKey}
        />
        <button
          type="button"
          onClick={() => setStep("choose_method")}
          className="mt-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}

    {step === "choose_shortfall_option" && pendingMethod && (
      <div>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_currency_heading}</label>
        <PaymentMethodGrid
          items={groupPaymentMethodOptions(pendingMethod.options).map((group) => ({
            key: group.coin,
            label: group.coin,
            minAmountRub: group.minAmountRub,
            provider: pendingMethod.provider,
            methodKey: pendingMethod.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
          minAmountPrefix={t.min_amount_prefix}
          onSelect={(key) => {
            const group = groupPaymentMethodOptions(pendingMethod.options).find((item) => item.coin === key);
            if (group) submitShortfallTopup(pendingMethod, group.representative);
          }}
        />
        <button
          type="button"
          onClick={() => setStep("choose_shortfall_method")}
          className="mt-3 text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}

    {step === "creating" && <p className="text-xs text-muted-foreground text-center">{t.purchase_creating}</p>}
    {step === "stars_pending" && (
      <div className="text-center space-y-2">
        <p className="text-xs text-foreground">{t.stars_pending_heading}</p>
        <p className="text-xs text-muted-foreground">{t.stars_pending_hint}</p>
        <button
          type="button"
          onClick={openStarsDeepLink}
          className={buttonVariants({ variant: "primary", className: "w-full" })}
        >
          {t.stars_open_button}
        </button>
        <button
          type="button"
          onClick={() => {
            router.refresh();
            onClose();
          }}
          className={buttonVariants({ variant: "secondary", className: "w-full" })}
        >
          {t.retry}
        </button>
      </div>
    )}
    {step === "completed" && (
      <div className="text-center space-y-3">
        <p className="text-xs text-green-500">{t.status_completed}</p>
        <button
          type="button"
          onClick={() => {
            router.refresh();
            onClose();
          }}
          className={buttonVariants({ variant: "secondary", className: "w-full" })}
        >
          {t.checkout_modal_close_button}
        </button>
      </div>
    )}
    {flow.remaining > 0 && step !== "completed" && step !== "stars_pending" && <p className="mt-3 text-xs text-muted-foreground text-center" role="timer">{statusT.cooldown.replace("{seconds}", String(flow.remaining))}</p>}
    {error && <p className="mt-3 text-xs text-accent-bright text-center">{error}</p>}
    </Modal>
  );
}
