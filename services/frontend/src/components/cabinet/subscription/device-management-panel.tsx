"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { formatCurrency } from "@/lib/format";
import type { CabinetPlan } from "@/lib/api";
import type { Translations, Locale } from "@/lib/i18n";
import { useSubscriptionQuote } from "@/hooks/use-subscription-quote";
import { AnimatedCurrency, AnimatedInteger } from "@/components/cabinet/subscription/checkout-primitives";
import { Modal } from "@/components/ui/modal";
import { buttonVariants, quantityStepperButtonClass } from "@/components/ui/button-variants";
import { paymentErrorMessage } from "@/lib/payment-errors";

export interface DeviceManagementPanelProps {
  currentLimit: number;
  maxLimit: number | null;
  addonCount: number;
  pendingAddonCount: number | null;
  devicesConnected: number;
  renewalPlan: CabinetPlan | null;
  renewalPeriodId: number | null;
  renewalPrice: string | null | undefined;
  renewalDurationDays: number | null | undefined;
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
  onClose: () => void;
}

type Step = "idle" | "buying" | "success" | "scheduling" | "scheduled" | "insufficient_balance" | "error";

const KNOWN_ERROR_KEYS = {
  device_addon_unavailable: "addon_unavailable",
  no_active_subscription: "addon_no_subscription",
  device_limit_max_exceeded: "addon_at_max",
} as const;

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function asAmountString(value: unknown): string | null {
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  if (typeof value === "string" && Number.isFinite(Number.parseFloat(value))) return value;
  return null;
}

function asAmount(value: string | null | undefined): number | null {
  if (!value) return null;
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function DeviceManagementPanel({
  currentLimit,
  maxLimit,
  addonCount,
  pendingAddonCount,
  devicesConnected,
  renewalPlan,
  renewalPeriodId,
  renewalPrice,
  renewalDurationDays,
  t,
  lang,
  usdRubRate,
  onClose,
}: DeviceManagementPanelProps) {
  const router = useRouter();
  const [delta, setDelta] = useState(0);
  const [step, setStep] = useState<Step>("idle");
  const [errorText, setErrorText] = useState<string | null>(null);
  const [price, setPrice] = useState<string | null>(null);
  const [requiredTopup, setRequiredTopup] = useState<string | null>(null);
  const [immediatePrice, setImmediatePrice] = useState<string | null>(null);
  const [immediateAmount, setImmediateAmount] = useState(0);
  const [immediateQuoteLoading, setImmediateQuoteLoading] = useState(false);
  const [immediateQuoteError, setImmediateQuoteError] = useState<string | null>(null);
  const lastGoodDeltaRef = useRef(0);

  const displayedLimit = currentLimit + delta;
  const floor = Math.max(0, currentLimit - addonCount);
  const atCeiling = maxLimit !== null && displayedLimit >= maxLimit;
  const busy = step === "buying" || step === "scheduling";
  const renewalQuoteEnabled = delta > 0 && renewalPlan !== null && renewalPeriodId !== null;

  const { quote: renewalQuote, loading: renewalQuoteLoading, error: renewalQuoteError } = useSubscriptionQuote({
    planId: renewalPlan?.id ?? 0,
    periodId: renewalQuoteEnabled ? renewalPeriodId : null,
    addonQuantity: Math.max(0, delta),
    enabled: renewalQuoteEnabled,
    resolveError: () => t.quote_error,
    onQuantityRejected: setDelta,
  });

  useEffect(() => {
    if (delta <= 0) {
      lastGoodDeltaRef.current = 0;
      setImmediatePrice(null);
      setImmediateAmount(0);
      setImmediateQuoteError(null);
      setImmediateQuoteLoading(false);
      return;
    }

    let cancelled = false;
    setImmediateQuoteLoading(true);
    fetch("/api/cabinet/subscription/device-addon/quote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quantity: delta }),
    })
      .then(async (res) => {
        const data = asRecord(await res.json().catch(() => null));
        if (cancelled) return;

        const errorCode = !res.ok
          ? typeof data?.detail === "string"
            ? data.detail
            : "addon_error"
          : typeof data?.error_code === "string"
            ? data.error_code
            : null;
        if (errorCode) {
          setImmediateQuoteError(errorCode);
          setImmediatePrice(null);
          setImmediateAmount(0);
          if (delta !== lastGoodDeltaRef.current) setDelta(lastGoodDeltaRef.current);
          return;
        }

        const nextImmediatePrice = asAmountString(data?.price);
        setImmediatePrice(nextImmediatePrice);
        setImmediateAmount(asAmount(nextImmediatePrice) ?? 0);
        setImmediateQuoteError(null);
        lastGoodDeltaRef.current = delta;
      })
      .catch(() => {
        if (!cancelled) {
          setImmediateQuoteError("addon_error");
          setImmediatePrice(null);
          setImmediateAmount(0);
        }
      })
      .finally(() => {
        if (!cancelled) setImmediateQuoteLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [delta]);

  async function handleIncrease() {
    if (delta <= 0) return;
    setStep("buying");
    setErrorText(null);
    try {
      const res = await fetch("/api/cabinet/subscription/device-addon/purchase", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quantity: delta }),
      });
      const data = asRecord(await res.json().catch(() => null));
      if (!res.ok) {
        const detail = data?.detail;
        const detailObject = asRecord(detail);
        if (res.status === 402 && detailObject) {
          setPrice(asAmountString(detailObject.price));
          setRequiredTopup(asAmountString(detailObject.required_topup));
          setStep("insufficient_balance");
          return;
        }
        const code = typeof detail === "string" ? detail : null;
        const paymentMessage = paymentErrorMessage(res.status, code, "", t);
        if (paymentMessage) {
          setErrorText(paymentMessage);
          setStep("error");
          return;
        }
        const key = code && code in KNOWN_ERROR_KEYS ? KNOWN_ERROR_KEYS[code as keyof typeof KNOWN_ERROR_KEYS] : null;
        setErrorText(key ? t[key] : t.addon_error);
        setStep("error");
        return;
      }
      setPrice(asAmountString(data?.price));
      setStep("success");
      setDelta(0);
      router.refresh();
    } catch {
      setErrorText(t.addon_error);
      setStep("error");
    }
  }

  async function handleDecrease() {
    if (delta >= 0) return;
    setStep("scheduling");
    setErrorText(null);
    try {
      const res = await fetch("/api/cabinet/subscription/device-addon/decrease", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_count: Math.max(0, addonCount + delta) }),
      });
      if (!res.ok) {
        const data = asRecord(await res.json().catch(() => null));
        const detail = typeof data?.detail === "string" ? data.detail : undefined;
        setErrorText(paymentErrorMessage(res.status, detail, "", t) || t.addon_decrease_error);
        setStep("error");
        return;
      }
      setStep("scheduled");
      setDelta(0);
      router.refresh();
    } catch {
      setErrorText(t.addon_decrease_error);
      setStep("error");
    }
  }

  const currentRenewalAmount = asAmount(renewalPrice);
  const renewalTotalAmount = asAmount(delta > 0 ? renewalQuote?.total : renewalPrice) ?? currentRenewalAmount;
  const pendingTargetLimit = pendingAddonCount === null ? null : floor + pendingAddonCount;

  return (
    <Modal
      onClose={onClose}
      closeLabel={t.checkout_modal_close_button}
      width="sm"
      panelClassName="max-h-[calc(100vh-2rem)] overflow-y-auto p-4 sm:p-5"
      labelledBy="device-management-modal-title"
    >
      <div className="mb-4 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="device-management-modal-title" className="text-sm font-semibold">{t.manage_slots_button}</h2>
          <p className="mt-1 text-xs text-muted-foreground">{t.addon_description}</p>
        </div>
      </div>

      {step === "success" ? (
        <div className="space-y-2">
          <p className="text-xs text-green-500">
            {t.addon_success}
            {price && <> — {formatCurrency(price, lang, usdRubRate)}</>}
          </p>
          <button type="button" onClick={() => setStep("idle")} className="text-xs text-muted-foreground transition-colors hover:text-foreground">
            {t.back_button}
          </button>
        </div>
      ) : step === "scheduled" ? (
        <div className="space-y-2">
          <p className="text-xs text-green-500">{t.addon_decrease_success}</p>
          <button type="button" onClick={() => setStep("idle")} className="text-xs text-muted-foreground transition-colors hover:text-foreground">
            {t.back_button}
          </button>
        </div>
      ) : step === "insufficient_balance" ? (
        <div className="space-y-2">
          <p className="text-xs text-accent-bright">
            {t.addon_insufficient_balance}
            {price && <>: {formatCurrency(price, lang, usdRubRate)}</>}
          </p>
          <Link
            href={requiredTopup ? `/balance?topup=${encodeURIComponent(requiredTopup)}` : "/balance"}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full text-xs" })}
          >
            {t.addon_topup_button}
          </Link>
          <button type="button" onClick={() => setStep("idle")} className="block text-xs text-muted-foreground transition-colors hover:text-foreground">
            {t.back_button}
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-3 text-xs">
            <span className="text-muted-foreground">{t.connected_devices_label}</span>
            <span className="font-semibold text-foreground">
              {devicesConnected} {t.devices_suffix} <AnimatedInteger value={displayedLimit} />
            </span>
          </div>

          <div className="flex items-center justify-between gap-3">
            <span className="text-xs text-muted-foreground">{t.device_slots_label}</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setDelta((value) => value - 1)}
                disabled={displayedLimit <= floor || busy}
                aria-label={t.addon_decrease_button}
                className={quantityStepperButtonClass}
              >
                −
              </button>
              <AnimatedInteger value={displayedLimit} className="w-8 text-center text-sm font-medium" />
              <button
                type="button"
                onClick={() => setDelta((value) => value + 1)}
                disabled={atCeiling || busy}
                aria-label={t.addon_buy_button}
                className={quantityStepperButtonClass}
              >
                +
              </button>
            </div>
          </div>

          {pendingTargetLimit !== null && (
            <p className="text-xs text-accent-bright">
              {t.renewal_pending_decrease_prefix} <span className="font-medium">{pendingTargetLimit}</span>{" "}
              {t.renewal_pending_decrease_suffix}
            </p>
          )}
          {delta < 0 && <p className="text-[11px] text-muted-foreground">{t.addon_decrease_notice}</p>}
          {delta === 0 && atCeiling && <p className="text-xs text-muted-foreground">{t.addon_at_max}</p>}

          <div className="space-y-1 border-t border-border/60 pt-3 text-xs">
            {addonCount > 0 && (
              <div className="flex justify-between gap-3 text-muted-foreground">
                <span>{t.device_current_renewal_label}</span>
                {currentRenewalAmount === null ? (
                  <span className="text-foreground">—</span>
                ) : (
                  <AnimatedCurrency value={currentRenewalAmount} lang={lang} usdRubRate={usdRubRate} className="text-foreground" />
                )}
              </div>
            )}
            <div
              className="flex justify-between gap-3 font-semibold text-accent-bright"
              aria-busy={immediateQuoteLoading}
            >
              <span>{t.device_cost_label}</span>
              <AnimatedCurrency value={immediateAmount} lang={lang} usdRubRate={usdRubRate} />
            </div>
            <div className="flex justify-between gap-3 pt-1 text-sm font-semibold text-foreground">
              <span>
                {t.device_plan_cost_label}
                {renewalDurationDays ? ` · ${renewalDurationDays} ${t.countdown_day}` : ""}
              </span>
              {renewalQuoteLoading && delta > 0 && renewalTotalAmount === null ? (
                <span>…</span>
              ) : renewalTotalAmount === null ? (
                <span>—</span>
              ) : (
                <AnimatedCurrency value={renewalTotalAmount} lang={lang} usdRubRate={usdRubRate} />
              )}
            </div>
          </div>

          {immediateQuoteError && (
            <p className="text-xs text-accent-bright">
              {immediateQuoteError in KNOWN_ERROR_KEYS
                ? t[KNOWN_ERROR_KEYS[immediateQuoteError as keyof typeof KNOWN_ERROR_KEYS]]
                : t.addon_error}
            </p>
          )}
          {renewalQuoteError && delta > 0 && <p className="text-xs text-accent-bright">{renewalQuoteError}</p>}

          <button
            type="button"
            onClick={delta > 0 ? handleIncrease : delta < 0 ? handleDecrease : undefined}
            disabled={busy || delta === 0 || (delta > 0 && (immediateQuoteLoading || !immediatePrice || !!immediateQuoteError))}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full" })}
          >
            {delta > 0 ? t.addon_buy_button : delta < 0 ? t.addon_decrease_button : t.addon_buy_button}
          </button>
          {step === "error" && errorText && <p className="text-center text-xs text-accent-bright">{errorText}</p>}
        </div>
      )}
    </Modal>
  );
}
