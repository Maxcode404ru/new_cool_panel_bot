"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { formatDate, formatDateTime, formatRub } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { GiftPromoChange, GiftPromoInfo, PromoApplyResult } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";
import { giftActivationMetrics, giftDurationDays } from "@/lib/gift";
import { promoActivateErrorKey } from "@/lib/promo-activate-error";

interface PromoActivateFormProps {
  t: Translations["promo_activate"];
  lang: Locale;
}

type Step = "form" | "activating" | "result";

function ineligibleMessage(
  reason: Extract<PromoApplyResult, { status: "ineligible" }>["reason"],
  promoType: Extract<PromoApplyResult, { status: "ineligible" }>["promo_type"],
  t: Translations["promo_activate"]
): string {
  switch (reason) {
    case "already_used":
      return promoType === "gift" ? t.ineligible_gift_already_used : t.ineligible_already_used;
    case "requires_active_subscription":
      return t.ineligible_requires_active_subscription;
    case "requires_no_active_subscription":
      return t.ineligible_requires_no_active_subscription;
    case "activation_in_progress":
      return t.ineligible_activation_in_progress;
    case "revoked":
      return t.ineligible_revoked;
    default:
      return t.generic_error;
  }
}

function giftPlanName(gift: GiftPromoInfo, lang: Locale): string {
  return (lang === "ru" ? gift.plan_name_ru : gift.plan_name_en) ?? gift.plan_name;
}

function successDetail(r: Extract<PromoApplyResult, { status: "success" }>, t: Translations["promo_activate"], lang: Locale) {
  if (r.promo_type === "balance_topup") {
    return (
      <>
        {t.success_balance_prefix} <span className="font-semibold">{formatRub(r.amount)}</span>
      </>
    );
  }
  if (r.promo_type === "subscription_days") {
    return (
      <>
        {t.success_days_prefix} <span className="font-semibold">{r.days}</span> {t.success_days_suffix}
      </>
    );
  }
  if (r.promo_type === "full_plan") {
    const planName = lang === "ru" ? r.plan_name_ru : r.plan_name_en;
    return (
      <>
        {t.success_plan_prefix} <span className="font-semibold">{planName}</span> {t.success_plan_days_prefix}{" "}
        <span className="font-semibold">{r.days}</span> {t.success_plan_days_suffix}
      </>
    );
  }
  if (r.promo_type === "gift") {
    const durationDays = giftDurationDays(r.gift, r.change);
    return (
      <>
        {t.gift_success_prefix} <span className="font-semibold">{giftPlanName(r.gift, lang)}</span>{" "}
        {t.gift_success_days_prefix} <span className="font-semibold">{durationDays}</span>{" "}
        {t.gift_success_days_suffix}{" "}
        {r.change.new_expires_at && (
          <>
            <br />
            <span className="text-xs text-muted-foreground">
              {t.gift_new_expiry_label} {formatDateTime(r.change.new_expires_at, lang)}
            </span>
          </>
        )}
      </>
    );
  }
  const planName = lang === "ru" ? r.plan_name_ru : r.plan_name_en;
  return (
    <>
      {t.success_discount_prefix} <span className="font-semibold">{r.discount_percent}%</span>{" "}
      {planName ? (
        <>
          {t.success_discount_specific_prefix} <span className="font-semibold">{planName}</span>
        </>
      ) : (
        t.success_discount_all_plans
      )}
      {r.discount_expires_at && (
        <>
          {" "}
          <br />
          <span className="text-xs text-muted-foreground">
            {t.success_discount_expires_prefix} {formatDateTime(r.discount_expires_at, lang)}
          </span>
        </>
      )}
    </>
  );
}

function GiftChangeSummary({
  gift,
  change,
  t,
  lang,
}: {
  gift: GiftPromoInfo;
  change: GiftPromoChange;
  t: Translations["promo_activate"];
  lang: Locale;
}) {
  const entitlements = giftActivationMetrics(gift, change);
  const metrics = [
    { label: t.gift_duration_label, value: `${entitlements.durationDays} ${t.success_plan_days_suffix}` },
    ...(change.converted_days > 0
      ? [{ label: t.gift_converted_days_label, value: `${change.converted_days} ${t.success_plan_days_suffix}` }]
      : []),
    { label: t.gift_devices_label, value: String(entitlements.deviceAddonQuantity) },
    { label: t.gift_result_devices_label, value: String(entitlements.resultingDeviceAddonCount) },
  ];

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 text-xs">
        <div className="min-w-0">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            {t.gift_current_plan_label}
          </p>
          <p className="mt-1 truncate text-sm font-semibold text-foreground">
            {change.current_plan_name ?? "—"}
          </p>
          {change.current_plan_expires_at && (
            <p className="mt-0.5 text-muted-foreground">
              {t.gift_current_expiry_label}{" "}
              <span className="whitespace-nowrap">{formatDate(change.current_plan_expires_at, lang)}</span>
            </p>
          )}
        </div>
        <div className="min-w-0">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            {t.gift_new_plan_label}
          </p>
          <p className="mt-1 truncate text-sm font-semibold text-accent-bright">{change.new_plan_name}</p>
          {change.new_expires_at && (
            <p className="mt-0.5 text-muted-foreground">
              {t.gift_new_expiry_label}{" "}
              <span className="whitespace-nowrap">{formatDate(change.new_expires_at, lang)}</span>
            </p>
          )}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-border/60 pt-3 text-xs">
        {metrics.map((metric) => (
          <div key={metric.label} className="min-w-0">
            <dt className="text-muted-foreground">{metric.label}</dt>
            <dd className="mt-0.5 text-sm font-medium text-foreground">{metric.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function PromoActivateForm({ t, lang }: PromoActivateFormProps) {
  const router = useRouter();
  const [code, setCode] = useState("");
  const [step, setStep] = useState<Step>("form");
  const [result, setResult] = useState<PromoApplyResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  async function activate(confirm = false) {
    if (!code.trim()) return;
    if (confirm) setConfirming(true);
    else setStep("activating");
    setError(null);
    try {
      const res = await fetch("/api/cabinet/promo/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: code.trim(), confirm }),
      });
      const data: (PromoApplyResult & { detail?: unknown }) | null = await res.json().catch(() => null);
      if (!res.ok || !data) {
        setResult(null);
        setError(t[promoActivateErrorKey(res.status, data?.detail)]);
        setStep("form");
        return;
      }
      setResult(data);
      setStep("result");
      if (data.status === "success") {
        router.refresh();
      }
    } catch {
      setResult(null);
      setError(t.generic_error);
      setStep("form");
    } finally {
      setConfirming(false);
    }
  }

  function reset() {
    setCode("");
    setResult(null);
    setError(null);
    setStep("form");
  }

  function cancelConfirmation() {
    setResult(null);
    setError(null);
    setStep("form");
  }

  if (step === "result" && result) {
    if (result.status === "success") {
      return (
        <div role="status" aria-live="polite" className="rounded-lg border border-green-500/30 bg-green-500/10 p-4 text-sm">
          <p className="font-semibold text-green-500 mb-1.5">
            {result.promo_type === "gift" ? t.gift_success_heading : t.success_heading}
          </p>
          <p className="text-foreground">{successDetail(result, t, lang)}</p>
          <ActivateAnotherButton t={t} onClick={reset} />
        </div>
      );
    }
    if (result.status === "confirmation_required") {
      return (
        <div role="status" aria-live="polite" className="rounded-lg border border-border bg-background/40 p-4 text-sm">
          <p className="font-semibold text-foreground">{t.gift_confirmation_heading}</p>
          <p className="mb-3 mt-1 text-xs leading-relaxed text-muted-foreground">{t.gift_confirmation_intro}</p>
          <GiftChangeSummary gift={result.gift} change={result.change} t={t} lang={lang} />
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => void activate(true)}
              disabled={confirming}
              className={buttonVariants({ variant: "primary", size: "md", className: "flex-1 whitespace-nowrap" })}
            >
              {confirming ? t.confirming : t.gift_confirm_button}
            </button>
            <button
              type="button"
              onClick={cancelConfirmation}
              disabled={confirming}
              className={buttonVariants({ variant: "secondary", size: "md", className: "flex-1 whitespace-nowrap" })}
            >
              {t.gift_cancel_button}
            </button>
          </div>
        </div>
      );
    }
    if (result.status === "ineligible") {
      return (
        <div role="status" aria-live="polite" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
          <p className="font-semibold text-amber-500 mb-1.5">{t.ineligible_heading}</p>
          <p className="text-foreground">{ineligibleMessage(result.reason, result.promo_type, t)}</p>
          <ActivateAnotherButton t={t} onClick={reset} />
        </div>
      );
    }
    return (
      <div role="status" aria-live="polite" className="rounded-lg border border-accent-bright/30 bg-accent-bright/10 p-4 text-sm">
        <p className="font-semibold text-accent-bright mb-1.5">{t.invalid_heading}</p>
        <p className="text-foreground">{t.invalid_message}</p>
        <ActivateAnotherButton t={t} onClick={reset} />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div>
        <label className="text-xs text-muted-foreground block mb-1.5" htmlFor="promo-activate-code">{t.code_label}</label>
        <input
          id="promo-activate-code"
          type="text"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder={t.code_placeholder}
          disabled={step === "activating"}
          className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50"
        />
      </div>
      <button
        type="button"
        onClick={() => void activate(false)}
        disabled={!code.trim() || step === "activating"}
        className={buttonVariants({ variant: "primary", className: "w-full disabled:opacity-40" })}
      >
        {step === "activating" ? t.activating : t.activate_button}
      </button>
      {error && <p className="text-xs text-accent-bright text-center" role="alert">{error}</p>}
    </div>
  );
}

function ActivateAnotherButton({ t, onClick }: { t: Translations["promo_activate"]; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="mt-2.5 text-xs text-accent-bright hover:opacity-80 underline">
      {t.activate_another_button}
    </button>
  );
}
