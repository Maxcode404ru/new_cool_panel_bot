"use client";

import type { Translations } from "@/lib/i18n";
import type { AdminPlan } from "@/lib/api";

interface PlanSelectProps {
  plans: AdminPlan[] | null;
  value: number | null;
  onChange: (planId: number | null) => void;
  allowAll?: boolean;
  t: Translations["admin_promo_codes"];
}

export function PlanSelect({ plans, value, onChange, allowAll, t }: PlanSelectProps) {
  if (plans === null) {
    return <p className="text-sm text-muted-foreground">{t.plans_unavailable}</p>;
  }

  const selectValue = value === null ? (allowAll ? "all" : "") : String(value);

  return (
    <select
      value={selectValue}
      onChange={(e) => onChange(e.target.value === "all" || e.target.value === "" ? null : Number(e.target.value))}
      className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
    >
      {allowAll && <option value="all">{t.discount_scope_all}</option>}
      {!allowAll && (
        <option value="" disabled>
          {t.field_plan_placeholder}
        </option>
      )}
      {plans.map((plan) => (
        <option key={plan.id} value={plan.id}>
          {plan.name_ru || plan.name_en || `#${plan.id}`}
          {!plan.is_active ? ` (${t.status_disabled})` : ""}
        </option>
      ))}
    </select>
  );
}
