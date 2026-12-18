"use client";

import { useState } from "react";
import { TrendingUp } from "lucide-react";
import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import { Card } from "@/components/ui/card";

interface EarningsToggleCardProps {
  today: string | undefined;
  month: string | undefined;
  allTime: string;
  t: Translations["referrals"];
}

type Period = "today" | "month" | "all_time";

export function EarningsToggleCard({ today, month, allTime, t }: EarningsToggleCardProps) {
  const [period, setPeriod] = useState<Period>("all_time");

  const values: Record<Period, string | undefined> = { today, month, all_time: allTime };
  const labels: Record<Period, string> = {
    today: t.period_today,
    month: t.period_month,
    all_time: t.period_all_time,
  };

  return (
    <Card>
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
        <TrendingUp size={18} />
        {t.earnings_heading}
      </div>
      <div className="text-3xl font-bold text-accent-bright mb-4">
        {values[period] !== undefined ? formatRub(values[period]!) : "—"}
      </div>
      <div className="flex gap-1.5">
        {(["today", "month", "all_time"] as const).map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => setPeriod(p)}
            className={`flex-1 px-2 py-1.5 rounded-md text-xs border transition-colors ${
              p === period ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
            }`}
          >
            {labels[p]}
          </button>
        ))}
      </div>
    </Card>
  );
}
