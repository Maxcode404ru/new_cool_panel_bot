"use client";

import { useState } from "react";
import { formatCurrency } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { PublicPaymentMethod, PublicPaymentMethodOption } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";
import { Modal } from "@/components/ui/modal";
import { PaymentMethodIcon } from "@/components/cabinet/payment-method-icon";
import { PaymentMethodList } from "@/components/cabinet/payment-method-list";
import { PaymentMethodGrid } from "@/components/cabinet/payment-method-grid";
import { groupPaymentMethodOptions } from "@/lib/payment-method-options";
import { publicPaymentMethodLabel } from "@/lib/payment-method-utils";

interface TopupMethodModalProps {
  methods: PublicPaymentMethod[];
  balance: string;
  lang: Locale;
  usdRubRate: string | null;
  t: Translations["balance"];
  initialAmount?: string;
  recommendedTopup: number | null;
  onSubmit: (method: PublicPaymentMethod, amount: number, option: PublicPaymentMethodOption | null) => void;
  onClose: () => void;
}

type Step = "method" | "amount" | "currency";

export function TopupMethodModal({
  methods,
  balance,
  lang,
  usdRubRate,
  t,
  initialAmount,
  recommendedTopup,
  onSubmit,
  onClose,
}: TopupMethodModalProps) {
  const [step, setStep] = useState<Step>("method");
  const [pendingMethod, setPendingMethod] = useState<PublicPaymentMethod | null>(null);
  const [amount, setAmount] = useState(initialAmount ?? "");
  const [error, setError] = useState<string | null>(null);

  function methodLabel(m: PublicPaymentMethod): string {
    return publicPaymentMethodLabel(m, lang);
  }

  function handlePick(method: PublicPaymentMethod) {
    setError(null);
    setPendingMethod(method);
    setStep("amount");
  }

  const effectiveMinAmount = pendingMethod?.min_amount_rub ?? 0;

  function handleSubmitAmount() {
    const value = parseFloat(amount.replace(",", "."));
    if (!Number.isFinite(value) || value <= 0) {
      setError(t.invalid_amount);
      return;
    }
    if (value < effectiveMinAmount) {
      setError(`${t.amount_below_minimum_prefix} ${formatCurrency(effectiveMinAmount, lang, usdRubRate)}`);
      return;
    }
    if (!pendingMethod) return;
    const currencyGroups = pendingMethod.provider === "heleket" ? groupPaymentMethodOptions(pendingMethod.options) : [];
    if (currencyGroups.length > 1) {
      setStep("currency");
      return;
    }
    onSubmit(pendingMethod, value, currencyGroups[0]?.representative ?? null);
  }

  function handleCurrencySelect(key: string) {
    if (!pendingMethod) return;
    const value = parseFloat(amount.replace(",", "."));
    const group = groupPaymentMethodOptions(pendingMethod.options).find((item) => item.coin === key);
    if (!group || !Number.isFinite(value) || value <= 0) return;
    if (value < group.minAmountRub) {
      setError(`${t.amount_below_minimum_prefix} ${formatCurrency(group.minAmountRub, lang, usdRubRate)}`);
      return;
    }
    onSubmit(pendingMethod, value, group.representative);
  }

  const heading = step === "method"
    ? t.choose_method_heading
    : step === "amount"
      ? t.amount_label
      : t.choose_currency_heading;

  return (
    <Modal onClose={onClose} closeLabel={t.method_modal_close_button}>
    <h2 className="text-base font-semibold mb-1">{heading}</h2>
    <p className="text-xs text-muted-foreground mb-4">
      {t.current_balance_label}: <span className="text-foreground font-medium">{formatCurrency(balance, lang, usdRubRate)}</span>
    </p>

    {step === "method" && (
      <PaymentMethodList
        items={methods.map((method) => ({
          key: `${method.provider}-${method.method_key}`,
          label: methodLabel(method),
          minAmountRub: method.min_amount_rub,
          provider: method.provider,
          methodKey: method.method_key,
        }))}
        lang={lang}
        usdRubRate={usdRubRate}
        minAmountPrefix={t.min_amount_prefix}
        onSelect={(key) => {
          const method = methods.find((item) => `${item.provider}-${item.method_key}` === key);
          if (method) handlePick(method);
        }}
      />
    )}

    {step === "amount" && pendingMethod && (
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-2 text-xs font-medium">
            <PaymentMethodIcon provider={pendingMethod.provider} methodKey={pendingMethod.method_key} label={methodLabel(pendingMethod)} />
            <span className="truncate">{methodLabel(pendingMethod)}</span>
          </span>
          <span className="text-[10px] text-muted-foreground">
            {t.min_amount_prefix} {formatCurrency(effectiveMinAmount, lang, usdRubRate)}
          </span>
        </div>

        {recommendedTopup !== null && recommendedTopup > 0 && (
          <div className="rounded-lg border border-accent/30 bg-accent/10 px-3 py-2.5 text-xs">
            <p className="text-foreground">
              {t.recommended_topup_prefix} <span className="font-semibold">{formatCurrency(recommendedTopup, lang, usdRubRate)}</span>{" "}
              {t.recommended_topup_suffix}
            </p>
            <button
              type="button"
              onClick={() => setAmount(recommendedTopup.toFixed(2))}
              className="mt-1.5 text-accent-bright hover:opacity-80 underline"
            >
              {t.use_recommended_button}
            </button>
          </div>
        )}

        <input
          type="text"
          inputMode="decimal"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          placeholder={t.amount_placeholder}
          className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
        />
        <button
          type="button"
          onClick={handleSubmitAmount}
          className={buttonVariants({ variant: "primary", className: "w-full" })}
        >
          {t.topup_button}
        </button>
        {error && <p className="text-xs text-accent-bright text-center">{error}</p>}
        <button
          type="button"
          onClick={() => {
            setError(null);
            setStep("method");
          }}
          className="text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}

    {step === "currency" && pendingMethod && (
      <div className="space-y-3">
        <div className="flex items-center gap-2 text-xs font-medium">
          <PaymentMethodIcon provider={pendingMethod.provider} methodKey={pendingMethod.method_key} label={methodLabel(pendingMethod)} />
          <span className="truncate">{methodLabel(pendingMethod)}</span>
        </div>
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
          onSelect={handleCurrencySelect}
        />
        <button
          type="button"
          onClick={() => setStep("amount")}
          className="text-xs text-muted-foreground hover:text-foreground transition-colors"
        >
          ← {t.back_button}
        </button>
      </div>
    )}
    </Modal>
  );
}
