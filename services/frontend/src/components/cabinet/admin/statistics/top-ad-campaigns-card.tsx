import { Megaphone } from "lucide-react";
import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import type { AdminAdCampaignsStats } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface TopAdCampaignsCardProps {
  stats: AdminAdCampaignsStats | null;
  t: Translations["admin_statistics"];
}

export function TopAdCampaignsCard({ stats, t }: TopAdCampaignsCardProps) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
        <Megaphone size={18} />
        {t.ad_campaigns_heading}
      </div>
      {stats === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.ad_campaigns_unavailable}</p>
      ) : stats.items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.ad_campaigns_empty}</p>
      ) : (
        <div className="space-y-2">
          {stats.items.map((item) => (
            <div
              key={item.id}
              className="flex items-center justify-between gap-3 bg-background/40 border border-border rounded-lg px-3 py-2 text-sm"
            >
              <span className="font-medium truncate">{item.name}</span>
              <div className="text-right shrink-0">
                <div className="font-semibold text-accent-bright">{formatRub(item.revenue)}</div>
                <div className="text-xs text-muted-foreground">
                  {t.registrations_label}: {item.registrations.toLocaleString("ru-RU")} · {t.conversion_percent_label}:{" "}
                  {item.conversion_percent}%
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
      {stats !== null && (
        <div className="flex items-center justify-between text-sm pt-3 mt-3 border-t border-border">
          <span className="text-muted-foreground">{t.ad_campaigns_all_time_label}</span>
          <span className="font-bold text-accent-bright">{formatRub(stats.all_time_revenue)}</span>
        </div>
      )}
    </Card>
  );
}
