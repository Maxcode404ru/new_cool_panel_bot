"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { formatDateTime, formatRub } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { PromoApplyResult } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";

interface PromoActivateFormProps {
  t: Translations["promo_activate"];
  lang: Locale;
}

type Step = "form" | "activating" | "result";

function ineligibleMessage(
  reason: Extract<PromoApplyResult, { status: "ineligible" }>["reason"],
  t: Translations["promo_activate"]
): string {
  switch (reason) {
    case "already_used":
      return t.ineligible_already_used;
    case "requires_active_subscription":
      return t.ineligible_requires_active_subscription;
    case "requires_no_active_subscription":
      return t.ineligible_requires_no_active_subscription;
  }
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

export function PromoActivateForm({ t, lang }: PromoActivateFormProps) {
  const router = useRouter();
  const [code, setCode] = useState("");
  const [step, setStep] = useState<Step>("form");
  const [result, setResult] = useState<PromoApplyResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function activate() {
    if (!code.trim()) return;
    setStep("activating");
    setError(null);
    try {
      const res = await fetch("/api/cabinet/promo/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: code.trim() }),
      });
      if (!res.ok) {
        setError(t.generic_error);
        setStep("form");
        return;
      }
      const data: PromoApplyResult = await res.json();
      setResult(data);
      setStep("result");
      if (data.status === "success") {
        router.refresh();
      }
    } catch {
      setError(t.generic_error);
      setStep("form");
    }
  }

  function reset() {
    setCode("");
    setResult(null);
    setError(null);
    setStep("form");
  }

  if (step === "result" && result) {
    if (result.status === "success") {
      return (
        <div className="rounded-lg border border-green-500/30 bg-green-500/10 p-4 text-sm">
          <p className="font-semibold text-green-500 mb-1.5">{t.success_heading}</p>
          <p className="text-foreground">{successDetail(result, t, lang)}</p>
          <ActivateAnotherButton t={t} onClick={reset} />
        </div>
      );
    }
    if (result.status === "ineligible") {
      return (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm">
          <p className="font-semibold text-amber-500 mb-1.5">{t.ineligible_heading}</p>
          <p className="text-foreground">{ineligibleMessage(result.reason, t)}</p>
          <ActivateAnotherButton t={t} onClick={reset} />
        </div>
      );
    }
    return (
      <div className="rounded-lg border border-accent-bright/30 bg-accent-bright/10 p-4 text-sm">
        <p className="font-semibold text-accent-bright mb-1.5">{t.invalid_heading}</p>
        <p className="text-foreground">{t.invalid_message}</p>
        <ActivateAnotherButton t={t} onClick={reset} />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div>
        <label className="text-xs text-muted-foreground block mb-1.5">{t.code_label}</label>
        <input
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
        onClick={activate}
        disabled={!code.trim() || step === "activating"}
        className={buttonVariants({ variant: "primary", className: "w-full disabled:opacity-40" })}
      >
        {step === "activating" ? t.activating : t.activate_button}
      </button>
      {error && <p className="text-xs text-accent-bright text-center">{error}</p>}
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
