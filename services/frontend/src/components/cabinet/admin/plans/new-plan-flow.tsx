"use client";

import { useState } from "react";
import type { Translations } from "@/lib/i18n";
import type { AdminPlanType, AdminSquad, AdminPrivilege } from "@/lib/api";
import { PlanForm } from "@/components/cabinet/admin/plans/plan-form";
import { cardVariants } from "@/components/ui/card";

interface NewPlanFlowProps {
  squads: AdminSquad[] | null;
  privileges: AdminPrivilege[] | null;
  t: Translations["admin_plans"];
}

const TYPE_OPTIONS: {
  type: AdminPlanType;
  labelKey: "type_badge_periodic" | "type_badge_daily" | "type_badge_trial";
  descKey: "type_periodic_desc" | "type_daily_desc" | "type_trial_desc";
}[] = [
  { type: "periodic", labelKey: "type_badge_periodic", descKey: "type_periodic_desc" },
  { type: "daily", labelKey: "type_badge_daily", descKey: "type_daily_desc" },
  { type: "trial", labelKey: "type_badge_trial", descKey: "type_trial_desc" },
];

export function NewPlanFlow({ squads, privileges, t }: NewPlanFlowProps) {
  const [type, setType] = useState<AdminPlanType | null>(null);

  if (type === null) {
    return (
      <div>
        <h2 className="text-base font-semibold mb-4">{t.choose_type_heading}</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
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

  return <PlanForm mode="create" planType={type} squads={squads} privileges={privileges} t={t} />;
}
