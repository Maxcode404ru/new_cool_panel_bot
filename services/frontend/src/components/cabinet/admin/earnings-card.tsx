import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import type { AdminEarningsStats } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon } from "@/components/cabinet/admin/admin-overview-icon";

interface EarningsCardProps {
  stats: AdminEarningsStats | null;
  t: Translations["admin"];
}

export function EarningsCard({ stats, t }: EarningsCardProps) {
  const rows: { label: string; value: string }[] = stats
    ? [
        { label: t.earnings_today, value: stats.today },
        { label: t.earnings_week, value: stats.week },
        { label: t.earnings_month, value: stats.month },
        { label: t.earnings_all_time, value: stats.all_time },
      ]
    : [];

  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm font-semibold mb-3">
        <AdminOverviewIcon name="earnings" size={18} className="text-accent-bright" />
        {t.earnings_heading}
      </div>
      {stats === null ? (
        <p className="text-sm">{t.summary_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((row) => (
            <div key={row.label} className="flex items-center justify-between text-sm">
              <span>{row.label}</span>
              <span className="font-semibold text-accent-bright">{formatRub(row.value)}</span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
