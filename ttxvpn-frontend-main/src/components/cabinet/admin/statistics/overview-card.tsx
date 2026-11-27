import { Activity } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import type { AdminStatisticsOverview } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface OverviewCardProps {
  stats: AdminStatisticsOverview | null;
  t: Translations["admin_statistics"];
}

export function OverviewCard({ stats, t }: OverviewCardProps) {
  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
        <Activity size={18} />
        {t.online_now_label}
      </div>
      {stats === null ? (
        <p className="text-sm text-muted-foreground">{t.overview_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          <div className="text-2xl font-bold text-accent-bright">{stats.online_now.toLocaleString("ru-RU")}</div>
          <div className="flex items-center justify-between text-sm pt-1">
            <span className="text-muted-foreground">{t.active_subscriptions_label}</span>
            <span className="font-semibold">{stats.active_subscriptions.toLocaleString("ru-RU")}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{t.ever_subscribed_label}</span>
            <span className="font-semibold">{stats.ever_subscribed.toLocaleString("ru-RU")}</span>
          </div>
        </div>
      )}
    </Card>
  );
}
