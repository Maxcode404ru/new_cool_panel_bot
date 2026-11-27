"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import type { Translations } from "@/lib/i18n";
import type { AdminPlan, AdminPromoCode, AdminPromoCodeInput, PromoType } from "@/lib/api";
import { ExpiryDatetimeField } from "@/components/cabinet/admin/promo-codes/expiry-datetime-field";
import { PlanSelect } from "@/components/cabinet/admin/promo-codes/plan-select";
import { buttonVariants } from "@/components/ui/button-variants";
import { Switch } from "@/components/ui/switch";

interface PromoCodeFormProps {
  mode: "create" | "edit";
  promoType: PromoType;
  initialPromo?: AdminPromoCode;
  promoId?: number;
  plans: AdminPlan[] | null;
  t: Translations["admin_promo_codes"];
}

function defaultExpiry(): string {
  const d = new Date();
  d.setDate(d.getDate() + 30);
  return d.toISOString();
}

function emptyPromo(promoType: PromoType): AdminPromoCodeInput {
  return {
    code: "",
    promo_type: promoType,
    balance_amount: promoType === "balance_topup" ? "100.00" : null,
    subscription_days: promoType === "subscription_days" ? 7 : null,
    plan_id: null,
    plan_duration_days: promoType === "full_plan" ? 30 : null,
    discount_percent: promoType === "discount" ? 10 : null,
    discount_plan_id: null,
    discount_duration_hours: promoType === "discount" ? 0 : null,
    max_uses: 0,
    expires_at: defaultExpiry(),
    is_active: true,
  };
}

function textInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

export function PromoCodeForm({ mode, promoType, initialPromo, promoId, plans, t }: PromoCodeFormProps) {
  const router = useRouter();
  const [promo, setPromo] = useState<AdminPromoCodeInput>(() =>
    initialPromo
      ? {
          code: initialPromo.code,
          promo_type: initialPromo.promo_type,
          balance_amount: initialPromo.balance_amount,
          subscription_days: initialPromo.subscription_days,
          plan_id: initialPromo.plan_id,
          plan_duration_days: initialPromo.plan_duration_days,
          discount_percent: initialPromo.discount_percent,
          discount_plan_id: initialPromo.discount_plan_id,
          discount_duration_hours: initialPromo.discount_duration_hours,
          max_uses: initialPromo.max_uses,
          expires_at: initialPromo.expires_at,
          is_active: initialPromo.is_active,
        }
      : emptyPromo(promoType)
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function set<K extends keyof AdminPromoCodeInput>(key: K, value: AdminPromoCodeInput[K]) {
    setPromo((prev) => ({ ...prev, [key]: value }));
  }

  const selectedPlan = plans?.find((p) => p.id === promo.plan_id) ?? null;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      const url = mode === "create" ? "/api/cabinet/admin/promo-codes" : `/api/cabinet/admin/promo-codes/${promoId}`;
      const method = mode === "create" ? "POST" : "PATCH";
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(promo),
      });
      if (!res.ok) throw new Error("save failed");
      router.push("/admin/marketing/promo-codes");
    } catch {
      setError(t.save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6 max-w-2xl">
      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_code}</label>
        <input
          type="text"
          value={promo.code}
          onChange={(e) => set("code", e.target.value.toUpperCase())}
          placeholder={t.field_code_placeholder}
          className={`w-64 uppercase ${textInputClass()}`}
        />
        <p className="text-xs text-muted-foreground mt-1">{t.field_code_hint}</p>
      </div>

      {promoType === "balance_topup" && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_balance_amount}</label>
          <input
            type="text"
            value={promo.balance_amount ?? ""}
            onChange={(e) => set("balance_amount", e.target.value)}
            className={`w-40 ${textInputClass()}`}
          />
        </div>
      )}

      {promoType === "subscription_days" && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_subscription_days}</label>
          <input
            type="number"
            min={1}
            value={promo.subscription_days ?? 1}
            onChange={(e) => set("subscription_days", Number(e.target.value))}
            className={`w-32 ${textInputClass()}`}
          />
          <p className="text-xs text-muted-foreground mt-1">{t.field_subscription_days_hint}</p>
        </div>
      )}

      {promoType === "full_plan" && (
        <>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_plan}</label>
            <PlanSelect plans={plans} value={promo.plan_id} onChange={(id) => set("plan_id", id)} t={t} />
            <p className="text-xs text-muted-foreground mt-1">{t.field_plan_hint}</p>
          </div>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_plan_duration}</label>
            {selectedPlan && selectedPlan.periods.length > 0 && (
              <div className="flex flex-wrap gap-2 mb-2">
                {selectedPlan.periods.map((period) => (
                  <button
                    key={period.id ?? period.duration_days}
                    type="button"
                    onClick={() => set("plan_duration_days", period.duration_days)}
                    className={`px-3 py-1.5 rounded-lg text-xs border transition-colors ${
                      promo.plan_duration_days === period.duration_days
                        ? "border-accent-mid bg-muted text-foreground"
                        : "border-border text-muted-foreground hover:bg-muted"
                    }`}
                  >
                    {period.duration_days} {t.days_suffix}
                  </button>
                ))}
              </div>
            )}
            <input
              type="number"
              min={1}
              value={promo.plan_duration_days ?? 1}
              onChange={(e) => set("plan_duration_days", Number(e.target.value))}
              className={`w-32 ${textInputClass()}`}
            />
            <p className="text-xs text-muted-foreground mt-1">{t.field_plan_duration_hint}</p>
          </div>
        </>
      )}

      {promoType === "discount" && (
        <>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_discount_percent}</label>
            <input
              type="number"
              min={1}
              max={100}
              value={promo.discount_percent ?? 1}
              onChange={(e) => set("discount_percent", Number(e.target.value))}
              className={`w-32 ${textInputClass()}`}
            />
          </div>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_discount_scope}</label>
            <PlanSelect
              plans={plans}
              value={promo.discount_plan_id}
              onChange={(id) => set("discount_plan_id", id)}
              allowAll
              t={t}
            />
          </div>
          <div>
            <label className="text-sm text-muted-foreground block mb-1.5">{t.field_discount_duration_hours}</label>
            <input
              type="number"
              min={0}
              value={promo.discount_duration_hours ?? 0}
              onChange={(e) => set("discount_duration_hours", Number(e.target.value))}
              className={`w-32 ${textInputClass()}`}
            />
            <p className="text-xs text-muted-foreground mt-1">{t.field_discount_duration_hours_hint}</p>
          </div>
        </>
      )}

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_max_uses}</label>
        <input
          type="number"
          min={0}
          value={promo.max_uses}
          onChange={(e) => set("max_uses", Number(e.target.value))}
          className={`w-32 ${textInputClass()}`}
        />
        <p className="text-xs text-muted-foreground mt-1">{t.field_max_uses_hint}</p>
      </div>

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_expires_heading}</label>
        <ExpiryDatetimeField
          value={promo.expires_at}
          onChange={(iso) => set("expires_at", iso)}
          timeLabel={t.field_expires_time}
          dateLabel={t.field_expires_date}
        />
      </div>

      <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground">
        <span>{t.field_is_active}</span>
        <Switch checked={promo.is_active} onCheckedChange={(checked) => set("is_active", checked)} ariaLabel={t.field_is_active} />
      </div>

      {error && <p className="text-sm text-accent-bright">{error}</p>}

      <div className="flex items-center gap-3 pt-2">
        <button
          type="submit"
          disabled={pending}
          className={buttonVariants({ variant: "primary" })}
        >
          {pending ? t.saving : mode === "create" ? t.create_submit_button : t.save_button}
        </button>
        <button
          type="button"
          onClick={() => router.push("/admin/marketing/promo-codes")}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t.cancel_button}
        </button>
      </div>
    </form>
  );
}
