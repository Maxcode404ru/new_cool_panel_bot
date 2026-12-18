import { PieChart } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import type { AdminSubscriptionStats } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface SubscriptionStatsCardProps {
  stats: AdminSubscriptionStats | null;
  t: Translations["admin_statistics"];
}

export function SubscriptionStatsCard({ stats, t }: SubscriptionStatsCardProps) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
        <PieChart size={18} />
        {t.subscription_stats_heading}
      </div>
      {stats === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.subscription_stats_unavailable}</p>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2">
            <div className="bg-background/40 border border-border rounded-md px-2.5 py-2 text-center">
              <div className="text-[11px] text-muted-foreground">{t.stat_active_label}</div>
              <div className="font-semibold text-green-500">{stats.active.toLocaleString("ru-RU")}</div>
            </div>
            <div className="bg-background/40 border border-border rounded-md px-2.5 py-2 text-center">
              <div className="text-[11px] text-muted-foreground">{t.stat_expired_label}</div>
              <div className="font-semibold text-muted-foreground">{stats.expired.toLocaleString("ru-RU")}</div>
            </div>
          </div>

          <div>
            <div className="text-xs text-muted-foreground mb-1.5">{t.new_subs_heading}</div>
            <div className="space-y-1">
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">{t.new_today_label}</span>
                <span className="font-semibold">{stats.new_today.toLocaleString("ru-RU")}</span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">{t.new_week_label}</span>
                <span className="font-semibold">{stats.new_week.toLocaleString("ru-RU")}</span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted-foreground">{t.new_month_label}</span>
                <span className="font-semibold">{stats.new_month.toLocaleString("ru-RU")}</span>
              </div>
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
