import type { Translations } from "@/lib/i18n";
import type { AdminHealthStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon } from "@/components/cabinet/admin/admin-overview-icon";

interface HealthMonitorCardProps {
  status: AdminHealthStatus | null;
  t: Translations["admin"];
}

export function HealthMonitorCard({ status, t }: HealthMonitorCardProps) {
  const rows: { label: string; up: boolean }[] = status
    ? [
        { label: t.health_backend, up: status.backend },
        { label: t.health_bot, up: status.bot },
        { label: t.health_database, up: status.database },
        { label: t.health_remnawave, up: status.remnawave },
      ]
    : [];

  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm font-semibold mb-3">
        <AdminOverviewIcon name="activity" size={18} className="text-accent-bright" />
        {t.health_heading}
      </div>
      {status === null ? (
        <p className="text-sm">{t.summary_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          {rows.map((row) => (
            <div key={row.label} className="flex items-center justify-between text-sm">
              <span>{row.label}</span>
              <span className="flex items-center gap-1.5 font-semibold">
                <span className={`w-1.5 h-1.5 rounded-full ${row.up ? "bg-green-500" : "bg-accent-bright"}`} />
                {row.up ? t.health_up : t.health_down}
              </span>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
