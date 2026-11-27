"use client";

import { useState } from "react";
import type { Translations } from "@/lib/i18n";
import type { AdminPlan, PromoType } from "@/lib/api";
import { PromoCodeForm } from "@/components/cabinet/admin/promo-codes/promo-code-form";
import { cardVariants } from "@/components/ui/card";

interface NewPromoCodeFlowProps {
  plans: AdminPlan[] | null;
  t: Translations["admin_promo_codes"];
}

const TYPE_OPTIONS: {
  type: PromoType;
  labelKey: "type_badge_balance_topup" | "type_badge_subscription_days" | "type_badge_full_plan" | "type_badge_discount";
  descKey: "type_balance_topup_desc" | "type_subscription_days_desc" | "type_full_plan_desc" | "type_discount_desc";
}[] = [
  { type: "balance_topup", labelKey: "type_badge_balance_topup", descKey: "type_balance_topup_desc" },
  { type: "subscription_days", labelKey: "type_badge_subscription_days", descKey: "type_subscription_days_desc" },
  { type: "full_plan", labelKey: "type_badge_full_plan", descKey: "type_full_plan_desc" },
  { type: "discount", labelKey: "type_badge_discount", descKey: "type_discount_desc" },
];

export function NewPromoCodeFlow({ plans, t }: NewPromoCodeFlowProps) {
  const [type, setType] = useState<PromoType | null>(null);

  if (type === null) {
    return (
      <div>
        <h2 className="text-base font-semibold mb-4">{t.choose_type_heading}</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {TYPE_OPTIONS.map((option) => (
            <button
              key={option.type}
              type="button"
              onClick={() => setType(option.type)}
              className={cardVariants({ padding: "md", className: "text-left hover:border-accent-mid hover:bg-muted hover:shadow-lg hover:shadow-accent/10 transition-[border-color,background-color,box-shadow] duration-500 ease-out" })}
            >
              <div className="text-sm font-semibold mb-1.5">{t[option.labelKey]}</div>
              <div className="text-xs text-muted-foreground">{t[option.descKey]}</div>
            </button>
          ))}
        </div>
      </div>
    );
  }

  return <PromoCodeForm mode="create" promoType={type} plans={plans} t={t} />;
}
