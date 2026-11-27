"use client";

import type { Translations } from "@/lib/i18n";
import type { AdminPlan, AdminPrivilegePlanDiscount } from "@/lib/api";

interface PlanDiscountsEditorProps {
  plans: AdminPlan[] | null;
  value: AdminPrivilegePlanDiscount[];
  onChange: (next: AdminPrivilegePlanDiscount[]) => void;
  t: Translations["admin_privileges"];
}

function pillClass(active: boolean): string {
  return `px-2.5 py-1 rounded-md text-xs border transition-colors ${
    active ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
  }`;
}

export function PlanDiscountsEditor({ plans, value, onChange, t }: PlanDiscountsEditorProps) {
  if (plans === null) {
    return <p className="text-sm text-muted-foreground">{t.plans_unavailable}</p>;
  }

  const availablePlans = plans.filter((p) => !value.some((d) => d.plan_id === p.id));

  function addPlan(planId: number) {
    onChange([...value, { plan_id: planId, discount_percent: 10, period_ids: [] }]);
  }

  function updateRow(planId: number, patch: Partial<AdminPrivilegePlanDiscount>) {
    onChange(value.map((d) => (d.plan_id === planId ? { ...d, ...patch } : d)));
  }

  function removeRow(planId: number) {
    onChange(value.filter((d) => d.plan_id !== planId));
  }

  function togglePeriod(planId: number, periodId: number) {
    const row = value.find((d) => d.plan_id === planId);
    if (!row) return;
    const has = row.period_ids.includes(periodId);
    updateRow(planId, { period_ids: has ? row.period_ids.filter((id) => id !== periodId) : [...row.period_ids, periodId] });
  }

  return (
    <div className="space-y-3">
      {value.length === 0 && <p className="text-xs text-muted-foreground">{t.discounts_empty}</p>}

      {value.map((row) => {
        const plan = plans.find((p) => p.id === row.plan_id);
        return (
          <div key={row.plan_id} className="border border-border rounded-lg p-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium">{plan ? plan.name_ru : `#${row.plan_id}`}</span>
              <button
                type="button"
                onClick={() => removeRow(row.plan_id)}
                className="text-xs text-muted-foreground hover:text-accent-bright transition-colors"
              >
                {t.remove_button}
              </button>
            </div>

            <div className="flex items-center gap-2">
              <label className="text-xs text-muted-foreground">{t.discount_percent_label}</label>
              <input
                type="number"
                min={1}
                max={100}
                value={row.discount_percent}
                onChange={(e) => updateRow(row.plan_id, { discount_percent: Number(e.target.value) })}
                className="w-20 bg-background/60 border border-border rounded-md px-2 py-1 text-sm focus:outline-hidden focus:border-accent-mid"
              />
              <span className="text-sm text-muted-foreground">%</span>
            </div>

            {plan && plan.periods.length > 0 && (
              <div>
                <p className="text-xs text-muted-foreground mb-1.5">{t.discount_periods_label}</p>
                <div className="flex flex-wrap gap-1.5">
                  <button type="button" onClick={() => updateRow(row.plan_id, { period_ids: [] })} className={pillClass(row.period_ids.length === 0)}>
                    {t.discount_all_periods}
                  </button>
                  {plan.periods
                    .filter((period): period is typeof period & { id: number } => period.id !== undefined)
                    .map((period) => (
                      <button
                        key={period.id}
                        type="button"
                        onClick={() => togglePeriod(row.plan_id, period.id)}
                        className={pillClass(row.period_ids.includes(period.id))}
                      >
                        {period.duration_days} {t.days_suffix}
                      </button>
                    ))}
                </div>
              </div>
            )}
          </div>
        );
      })}

      {availablePlans.length > 0 && (
        <select
          defaultValue=""
          onChange={(e) => {
            const id = Number(e.target.value);
            if (id) addPlan(id);
            e.target.value = "";
          }}
          className="bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
        >
          <option value="" disabled>
            {t.add_plan_placeholder}
          </option>
          {availablePlans.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name_ru}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}
