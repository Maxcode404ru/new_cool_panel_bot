"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Gift, LoaderCircle } from "lucide-react";
import { formatCurrency } from "@/lib/format";
import { usePaymentFlow } from "@/components/cabinet/payments/payment-flow-provider";
import { publicPaymentMethodLabel } from "@/lib/payment-method-utils";
import { PaymentMethodGrid } from "@/components/cabinet/payment-method-grid";
import { PaymentMethodList } from "@/components/cabinet/payment-method-list";
import { getTranslations, type Translations, type Locale } from "@/lib/i18n";
import type { BalancePurchaseResponse, CabinetPlan, CabinetTelegramCommunityOfferStatus, PromoApplyResult, PublicPaymentMethod, PublicPaymentMethodOption, SubscriptionQuote, ShortfallTopupResponse } from "@/lib/api";
import { PlanDiscountBadge } from "@/components/cabinet/subscription/plan-discount-badge";
import { effectivePlanDiscountPercent } from "@/lib/plan-discount";
import { AnimatedCurrency, AnimatedInteger, CheckoutSkeleton } from "@/components/cabinet/subscription/checkout-primitives";
import { clampAddonQuantity, maxAddonQuantity, periodSavings, quoteCheckoutDiscount } from "@/lib/subscription-checkout";
import { useSubscriptionQuote } from "@/hooks/use-subscription-quote";
import { buttonVariants, quantityStepperButtonClass } from "@/components/ui/button-variants";
import { Modal } from "@/components/ui/modal";
import { Presence, Reveal } from "@/components/ui/presence";
import { FADE_HIDDEN, FADE_VISIBLE, SKELETON_FADE_TRANSITION, SWAP_TRANSITION } from "@/lib/motion";
import { groupPaymentMethodOptions } from "@/lib/payment-method-options";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { paymentErrorMessage } from "@/lib/payment-errors";
import type { PaymentProvider } from "@/lib/payment-providers";
import {
  filterPaymentMethodsForScenario,
  paymentResponseMatchesProvider,
  planPurchaseDispatch,
  planShortfallDispatch,
} from "@/lib/payment-dispatch";
import { promoActivateErrorKey } from "@/lib/promo-activate-error";
import { Badge } from "@/components/ui/badge";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";
import { IconsaxCopy } from "@/components/ui/iconsax-link-icons";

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
  /** Gift checkout shares the period/device flow but never changes the buyer's plan. */
  initialGift?: boolean;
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
  initialGift = false,
  onClose,
}: PlanCheckoutModalProps) {
  const router = useRouter();
  const giftMode = initialGift;
  const [periodId, setPeriodId] = useState<number | null>(initialPeriodId ?? plan.periods[0]?.id ?? null);
  const carriedAddonSlots = !giftMode && Number.isFinite(carriedAddonQuantity)
    ? Math.max(0, Math.floor(carriedAddonQuantity))
    : 0;
  const [addonQuantity, setAddonQuantity] = useState(() => clampAddonQuantity(plan, initialAddonQuantity, carriedAddonSlots));
  const [step, setStep] = useState<Step>("choose_period");
  const [error, setError] = useState<string | null>(null);
  const [promoCode, setPromoCode] = useState("");
  const [promoCheckedCode, setPromoCheckedCode] = useState<string | null>(null);
  const [promoAppliedCode, setPromoAppliedCode] = useState<string | null>(null);
  const [promoApplying, setPromoApplying] = useState(false);
  const [promoFeedback, setPromoFeedback] = useState<{ type: "success" | "invalid" | "info" | "error"; message: string } | null>(null);
  const [pendingMethod, setPendingMethod] = useState<PublicPaymentMethod | null>(null);
  const [giftCode, setGiftCode] = useState<string | null>(null);
  const { copied, showCopied } = useCopyFeedback();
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
    isGift: giftMode,
    resolveError: (code) => code === "gift_plan_not_public"
      ? t.gift_plan_not_public
      : code === "community_membership_unavailable"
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
  const giftUnavailable = giftMode && quote !== null && quote.mode !== "gift";
  const quoteRetryable = quoteError !== null
    && quoteError !== t.community_membership_unavailable
    && quoteError !== t.gift_plan_not_public;
  const normalizedPromoCode = promoCode.trim().toUpperCase();
  const promoApplied = Boolean(normalizedPromoCode && normalizedPromoCode === promoAppliedCode);
  const promoInputDisabled = promoApplying || promoFeedback?.type === "invalid" || promoFeedback?.type === "error";

  useEffect(() => {
    if (!promoFeedback) return;
    const duration = promoFeedback.type === "success" ? 2000 : 3000;
    const timer = window.setTimeout(() => setPromoFeedback(null), duration);
    return () => window.clearTimeout(timer);
  }, [promoFeedback]);

  const purchaseMethods = filterPaymentMethodsForScenario(paymentMethods, giftMode ? "gift" : "purchase");
  const shortfallMethods = filterPaymentMethodsForScenario(paymentMethods, "shortfall");
  const siteMethods = purchaseMethods.filter((m) => m.provider !== "stars");
  const starsMethod = !giftMode && carriedAddonSlots + addonQuantity === 0
    ? purchaseMethods.find((m) => m.provider === "stars")
    : undefined;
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
        body: JSON.stringify({ code, confirm: false }),
      });
      const result = await res.json().catch(() => null) as (PromoApplyResult & { detail?: unknown }) | null;
      if (!res.ok) {
        const errorKey = promoActivateErrorKey(res.status, result?.detail);
        setPromoFeedback({
          type: "error",
          message: errorKey === "gift_review_required"
            ? t.promo_gift_review_required
            : errorKey === "account_changed_retry"
              ? t.payment_account_changed_error
              : t.promo_apply_error,
        });
        return;
      }
      if (!result || typeof result !== "object" || !("status" in result)) {
        setPromoFeedback({ type: "error", message: t.promo_apply_error });
        return;
      }

      setPromoCheckedCode(code);
      if (result.status === "success") {
        setPromoAppliedCode(code);
        setPromoFeedback({
          type: "success",
          message: result.promo_type === "gift" ? t.promo_gift_applied : t.promo_applied,
        });
        retryQuote();
        router.refresh();
        return;
      }
      if (result.status === "confirmation_required") {
        setPromoFeedback({ type: "info", message: t.promo_gift_confirmation_required });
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
    if (giftUnavailable) { setError(t.gift_unavailable); return; }
    if (normalizedPromoCode && promoFeedback?.type === "error" && normalizedPromoCode !== promoCheckedCode) return;
    if (normalizedPromoCode && normalizedPromoCode !== promoCheckedCode) {
      void activatePromoCode(normalizedPromoCode);
      return;
    }
    setStep("choose_method");
  }

  async function handlePurchaseResponse(res: Response, provider: PaymentProvider) {
    const data = await res.json();
    if (!res.ok) {
      flow.recordLimit(res, data);
      setError(paymentErrorMessage(res.status, data.detail, t.purchase_error, t, data.error_number));
      setStep("choose_method");
      return;
    }
    if (!paymentResponseMatchesProvider(data, provider)) {
      setError(t.purchase_error);
      setStep("choose_method");
      return;
    }
    flow.start(data);
    onClose();
  }

  async function submitPurchase(method: PublicPaymentMethod, option: PublicPaymentMethodOption | null) {
    if (!selectedPeriod) return;
    if (giftUnavailable) { setError(t.gift_unavailable); setStep("choose_period"); return; }
    if (flow.remaining > 0) { setError(t.payment_cooldown_error); return; }
    const dispatchPlan = planPurchaseDispatch({
      catalog: paymentMethods,
      method,
      option,
      planId: plan.id,
      periodId: selectedPeriod.id,
      addonQuantity,
      carriedAddonQuantity: carriedAddonSlots,
      isGift: giftMode,
    });
    if (!dispatchPlan) {
      setError(t.payment_disabled_error);
      setStep("choose_method");
      return;
    }
    if (dispatchPlan.kind === "stars") {
      openStarsDeepLink();
      setStep("stars_pending");
      return;
    }
    setStep("creating");
    setError(null);
    try {
      const res = await fetch(dispatchPlan.route, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(dispatchPlan.body),
      });
      await handlePurchaseResponse(res, dispatchPlan.provider);
    } catch {
      setError(t.purchase_error);
      setStep("choose_method");
    }
  }

  async function submitShortfallTopup(method: PublicPaymentMethod, option: PublicPaymentMethodOption | null) {
    if (!selectedPeriod) return;
    if (giftUnavailable) { setError(t.gift_unavailable); setStep("choose_period"); return; }
    if (flow.remaining > 0) { setError(t.payment_cooldown_error); return; }
    const dispatchPlan = planShortfallDispatch({
      catalog: paymentMethods,
      method,
      option,
      planId: plan.id,
      periodId: selectedPeriod.id,
      addonQuantity,
      carriedAddonQuantity: carriedAddonSlots,
      isGift: giftMode,
    });
    if (!dispatchPlan || dispatchPlan.kind !== "invoice") {
      setError(t.payment_disabled_error);
      setStep("choose_shortfall_method");
      return;
    }
    setStep("creating");
    setError(null);
    try {
      const res = await fetch(dispatchPlan.route, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(dispatchPlan.body),
      });
      const data = await res.json();
      if (!res.ok) {
        flow.recordLimit(res, data);
        setError(paymentErrorMessage(res.status, data.detail, t.purchase_error, t, data.error_number));
        setStep("choose_shortfall_method");
        return;
      }
      const result = data as ShortfallTopupResponse | null;
      if (
        !result ||
        typeof result.payment_id !== "number" ||
        !Number.isSafeInteger(result.payment_id) ||
        result.payment_id <= 0 ||
        !paymentResponseMatchesProvider(result, dispatchPlan.provider, { requireProvider: true })
      ) throw new Error("invalid payment response");
      flow.start(data);
      onClose();
    } catch {
      setError(t.purchase_error);
      setStep("choose_shortfall_method");
    }
  }

  async function handleBalancePurchase() {
    if (!selectedPeriod) return;
    if (giftUnavailable) { setError(t.gift_unavailable); setStep("choose_period"); return; }
    setStep("creating");
    setError(null);
    try {
      const res = await fetch("/api/cabinet/subscription/purchase/balance", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan_id: plan.id, period_id: selectedPeriod.id, device_addon_quantity: addonQuantity, is_gift: giftMode }),
      });
      if (res.status === 402) {
        setStep("choose_period");
        retryQuote();
        return;
      }
      const data = await res.json().catch(() => null) as (BalancePurchaseResponse & { detail?: unknown; error_number?: unknown }) | null;
      if (!res.ok) {
        setError(paymentErrorMessage(res.status, data?.detail, t.purchase_error, t, data?.error_number));
        setStep("choose_method");
        return;
      }
      if (giftMode) {
        const code = typeof data?.gift_code === "string" ? data.gift_code.trim() : "";
        if (!code) {
          setError(t.gift_code_missing);
          setStep("choose_method");
          return;
        }
        setGiftCode(code);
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
    if (method.provider === "heleket" && groupPaymentMethodOptions(method.options).length > 1) {
      setPendingMethod(method);
      setStep("choose_option");
      return;
    }
    void submitPurchase(method, method.provider === "heleket"
      ? groupPaymentMethodOptions(method.options)[0]?.representative ?? null
      : method.options[0] ?? null);
  }

  function handleChooseShortfallMethodKey(key: string) {
    const method = resolveMethod(shortfallMethods, key);
    if (!method) return;
    if (method.provider === "heleket" && groupPaymentMethodOptions(method.options).length > 1) {
      setPendingMethod(method);
      setStep("choose_shortfall_option");
      return;
    }
    void submitShortfallTopup(method, method.provider === "heleket"
      ? groupPaymentMethodOptions(method.options)[0]?.representative ?? null
      : method.options[0] ?? null);
  }

  async function copyGiftCode() {
    if (!giftCode) return;
    try {
      await navigator.clipboard.writeText(giftCode);
    } catch {
      return;
    }
    showCopied();
  }

  return (
    <Modal onClose={onClose} closeLabel={t.checkout_modal_close_button} dismissible={!busy} labelledBy="checkout-modal-title">
    <div className="mb-4 flex min-w-0 items-center justify-between gap-2 pr-8">
      <h2 id="checkout-modal-title" className="min-w-0 text-base font-semibold">
        <PlanName name={plan.display_name ?? plan.name} planId={plan.id} iconRevision={plan.icon_revision} />
      </h2>
      <PlanDiscountBadge percent={effectivePlanDiscountPercent(plan, selectedPeriod?.id ?? null, communityOffer, telegramId)} label={t.period_discount} />
    </div>
    {giftMode && (
      <div className="mb-4">
        <Badge variant="accent" className="gap-1.5">
          <Gift size={12} aria-hidden="true" />
          {t.gift_mode_badge}
        </Badge>
      </div>
    )}

    {step === "choose_period" && (
      <Presence mode="wait" initial={false}>
        {quoteInitialLoading ? (
          <Reveal key="checkout-skeleton" from={FADE_HIDDEN} to={FADE_VISIBLE} transition={SKELETON_FADE_TRANSITION}>
            <CheckoutSkeleton periodCount={plan.periods.length} />
          </Reveal>
        ) : (
          <Reveal key="checkout-content" from={FADE_HIDDEN} to={FADE_VISIBLE} transition={SWAP_TRANSITION}>
      <div className="space-y-3">
        {giftMode && (
          <div className="rounded-lg border border-accent-mid/40 bg-accent/10 px-3 py-2 text-xs text-foreground">
            {t.gift_checkout_notice}
          </div>
        )}
        {giftUnavailable && (
          <p className="text-xs text-accent-bright" role="alert">{t.gift_unavailable}</p>
        )}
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
              className={`text-xs ${promoFeedback.type === "success" ? "text-green-500" : promoFeedback.type === "info" ? "text-muted-foreground" : "text-accent-bright"}`}
            >
              {promoFeedback.message}
            </p>
          )}
        </div>
        {quoteError && (
          <div className="space-y-2">
            <p className="text-xs text-accent-bright" role="alert">{quoteError}</p>
            {quoteRetryable && (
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
              {giftMode ? t.gift_pay_button_prefix : t.pay_button_prefix}{" "}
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
        {giftMode && (
          <p className="text-xs text-muted-foreground mb-3">{t.gift_provider_notice}</p>
        )}
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_method_heading}</label>
        {gridMethods.length === 0 ? (
          <p role="status" className="text-xs text-muted-foreground text-center">{t.payment_methods_empty}</p>
        ) : (
          <PaymentMethodList
            items={gridMethods.map((m) => ({
              key: `${m.provider}-${m.method_key}`,
              label: methodLabel(m),
              provider: m.provider,
              methodKey: m.method_key,
            }))}
            lang={lang}
            usdRubRate={usdRubRate}
            onSelect={handleChooseMethodKey}
          />
        )}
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
            provider: pendingMethod.provider,
            methodKey: pendingMethod.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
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
        {giftMode && (
          <p className="text-xs text-muted-foreground mb-3">{t.gift_provider_notice}</p>
        )}
        <label className="text-xs text-muted-foreground block mb-1.5">{t.choose_method_heading}</label>
        {shortfallMethods.length === 0 ? (
          <p role="status" className="text-xs text-muted-foreground text-center">{t.payment_methods_empty}</p>
        ) : (
          <PaymentMethodList
            items={shortfallMethods.map((m) => ({
              key: `${m.provider}-${m.method_key}`,
              label: methodLabel(m),
              provider: m.provider,
              methodKey: m.method_key,
            }))}
            lang={lang}
            usdRubRate={usdRubRate}
            onSelect={handleChooseShortfallMethodKey}
          />
        )}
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
            provider: pendingMethod.provider,
            methodKey: pendingMethod.method_key,
          }))}
          lang={lang}
          usdRubRate={usdRubRate}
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
        {giftMode && giftCode ? (
          <>
            <p className="text-sm font-semibold text-green-500">{t.gift_success_heading}</p>
            <p className="text-xs text-muted-foreground">{t.gift_success_hint}</p>
            <code className="block w-full min-w-0 truncate rounded-md border border-border bg-background/60 px-3 py-2 text-sm font-semibold">
              {giftCode}
            </code>
            <button
              type="button"
              onClick={() => void copyGiftCode()}
              className={buttonVariants({
                variant: "secondary",
                size: "sm",
                className: copied ? "copy-outline w-full border-transparent text-foreground" : "w-full",
              })}
            >
              {copied && <CopyOutline />}
              <IconsaxCopy size={16} />
              {copied ? t.gift_code_copied_label : t.gift_code_copy_button}
            </button>
            <p className="text-xs text-muted-foreground">{t.gift_code_keep_notice}</p>
          </>
        ) : (
          <p className="text-xs text-green-500">{t.status_completed}</p>
        )}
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
    {error && <p role="alert" className="mt-3 text-xs text-accent-bright text-center">{error}</p>}
    </Modal>
  );
}
