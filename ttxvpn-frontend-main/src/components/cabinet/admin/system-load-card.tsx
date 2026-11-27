import { formatBytes, formatUptime } from "@/lib/format";
import { formatAdminDiskUsage } from "@/lib/admin-disk-usage";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminSystemStats } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { AdminOverviewIcon } from "@/components/cabinet/admin/admin-overview-icon";

interface SystemLoadCardProps {
  stats: AdminSystemStats | null;
  t: Translations["admin"];
  lang: Locale;
}

export function SystemLoadCard({ stats, t, lang }: SystemLoadCardProps) {
  const diskUsage = stats ? formatAdminDiskUsage(stats.disk_used_bytes, stats.disk_free_bytes) : null;

  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm font-semibold mb-3">
        <AdminOverviewIcon name="cpu" size={18} className="text-accent-bright" />
        {t.system_heading}
      </div>
      {stats === null ? (
        <p className="text-sm">{t.summary_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-sm">
            <span>{t.system_cpu}</span>
            <span className="font-semibold">{stats.cpu_percent.toFixed(0)}%</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span>{t.system_memory}</span>
            <span className="font-semibold whitespace-nowrap">
              {formatBytes(stats.memory_used_bytes)} / {formatBytes(stats.memory_total_bytes)}
            </span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span>{t.system_disk}</span>
            <span className="font-semibold whitespace-nowrap">{diskUsage ?? "—"}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span>{t.system_uptime}</span>
            <span className="font-semibold">{formatUptime(stats.uptime_seconds, lang)}</span>
          </div>
        </div>
      )}
    </Card>
  );
}
