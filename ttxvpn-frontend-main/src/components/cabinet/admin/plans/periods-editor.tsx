"use client";

import type { Translations } from "@/lib/i18n";
import type { AdminPlanPeriod } from "@/lib/api";

interface PeriodsEditorProps {
  periods: AdminPlanPeriod[];
  onChange: (periods: AdminPlanPeriod[]) => void;
  t: Translations["admin_plans"];
}

export function PeriodsEditor({ periods, onChange, t }: PeriodsEditorProps) {
  function update(index: number, field: "duration_days" | "price", value: string) {
    const next = periods.map((p, i) =>
      i === index ? { ...p, [field]: field === "duration_days" ? Number(value) : value } : p
    );
    onChange(next);
  }

  function remove(index: number) {
    onChange(periods.filter((_, i) => i !== index));
  }

  function add() {
    onChange([...periods, { duration_days: 30, price: "0.00" }]);
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <label className="text-sm text-muted-foreground">{t.field_periods_heading}</label>
        <button type="button" onClick={add} className="text-xs text-accent-bright transition-opacity hover:opacity-80">
          {t.add_period_button}
        </button>
      </div>
      <div className="space-y-2">
        {periods.map((period, index) => (
          <div key={index} className="flex items-center gap-2">
            <input
              type="number"
              min={1}
              value={period.duration_days}
              onChange={(e) => update(index, "duration_days", e.target.value)}
              placeholder={t.field_period_days}
              className="w-28 bg-background/60 border border-border rounded-md px-2 py-1.5 text-sm focus:outline-hidden focus:border-accent-mid"
            />
            <input
              type="text"
              value={period.price}
              onChange={(e) => update(index, "price", e.target.value)}
              placeholder={t.field_period_price}
              className="flex-1 bg-background/60 border border-border rounded-md px-2 py-1.5 text-sm focus:outline-hidden focus:border-accent-mid"
            />
            <button
              type="button"
              onClick={() => remove(index)}
              aria-label={t.remove_period_button}
              className="shrink-0 rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright"
            >
              {t.remove_period_button}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
