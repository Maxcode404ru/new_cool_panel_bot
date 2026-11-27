import { Server } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import type { AdminStatisticsOverview } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface NodesSummaryCardProps {
  stats: AdminStatisticsOverview | null;
  t: Translations["admin_statistics"];
}

export function NodesSummaryCard({ stats, t }: NodesSummaryCardProps) {
  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
        <Server size={18} />
        {t.nodes_heading}
      </div>
      {stats === null ? (
        <p className="text-sm text-muted-foreground">{t.overview_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          <div className="text-2xl font-bold">
            {stats.nodes_online.toLocaleString("ru-RU")}
            <span className="text-base text-muted-foreground"> / {stats.nodes_total.toLocaleString("ru-RU")}</span>
          </div>
          <div className="flex items-center justify-between text-sm pt-1">
            <span className="text-muted-foreground">{t.nodes_online_label}</span>
            <span className="font-semibold text-green-500">{stats.nodes_online.toLocaleString("ru-RU")}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{t.nodes_total_label}</span>
            <span className="font-semibold">{stats.nodes_total.toLocaleString("ru-RU")}</span>
          </div>
        </div>
      )}
    </Card>
  );
}
