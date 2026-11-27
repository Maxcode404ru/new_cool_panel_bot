import type { Translations } from "@/lib/i18n";
import type { AdminUserStats } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon } from "@/components/cabinet/admin/admin-overview-icon";

interface UserStatsCardProps {
  stats: AdminUserStats | null;
  t: Translations["admin"];
}

export function UserStatsCard({ stats, t }: UserStatsCardProps) {
  const rows: { label: string; value: number }[] = stats
    ? [
        { label: t.users_total, value: stats.total },
        { label: t.users_active, value: stats.active },
        { label: t.users_trial, value: stats.trial },
        { label: t.users_inactive, value: stats.inactive },
        { label: t.users_banned, value: stats.banned },
      ]
    : [];

  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm font-semibold mb-3">
        <AdminOverviewIcon name="users" size={18} className="text-accent-bright" />
        {t.users_heading}
      </div>
      {stats === null ? (
        <p className="text-sm">{t.summary_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((row) => (
            <div key={row.label} className="flex items-center justify-between text-sm">
              <span>{row.label}</span>
              <span className="font-semibold">{row.value.toLocaleString("ru-RU")}</span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
