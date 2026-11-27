"use client";

import { useState } from "react";
import { Trophy } from "lucide-react";
import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import type { AdminTopReferralItem, TopReferralsSort } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface TopReferralsCardProps {
  byCount: AdminTopReferralItem[] | null;
  byRevenue: AdminTopReferralItem[] | null;
  t: Translations["admin_statistics"];
}

function displayName(item: AdminTopReferralItem): string {
  return item.username ? `@${item.username}` : String(item.telegram_id);
}

export function TopReferralsCard({ byCount, byRevenue, t }: TopReferralsCardProps) {
  const [sort, setSort] = useState<TopReferralsSort>("revenue");
  const items = sort === "count" ? byCount : byRevenue;

  return (
    <Card>
      <div className="flex items-center justify-between gap-2 mb-4">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Trophy size={18} />
          {t.top_referrals_heading}
        </div>
        <div className="flex gap-1">
          <button
            type="button"
            onClick={() => setSort("revenue")}
            className={`px-2 py-1 rounded-md text-xs border transition-colors ${
              sort === "revenue" ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
            }`}
          >
            {t.sort_by_revenue}
          </button>
          <button
            type="button"
            onClick={() => setSort("count")}
            className={`px-2 py-1 rounded-md text-xs border transition-colors ${
              sort === "count" ? "border-accent-mid bg-muted text-foreground" : "border-border text-muted-foreground hover:bg-muted"
            }`}
          >
            {t.sort_by_count}
          </button>
        </div>
      </div>

      {items === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.top_referrals_unavailable}</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.top_referrals_empty}</p>
      ) : (
        <div className="space-y-2">
          {items.map((item, idx) => (
            <div
              key={item.user_id}
              className="flex items-center justify-between gap-3 bg-background/40 border border-border rounded-lg px-3 py-2 text-sm"
            >
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-xs text-muted-foreground w-4 shrink-0">{idx + 1}</span>
                <span className="font-medium truncate">{displayName(item)}</span>
              </div>
              <div className="text-right shrink-0">
                {sort === "revenue" ? (
                  <>
                    <div className="font-semibold text-accent-bright">{formatRub(item.earnings_total)}</div>
                    <div className="text-xs text-muted-foreground">
                      {item.invited_count.toLocaleString("ru-RU")} {t.invited_count_suffix}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="font-semibold">
                      {item.invited_count.toLocaleString("ru-RU")} <span className="text-xs text-muted-foreground">{t.invited_count_suffix}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">{formatRub(item.earnings_total)}</div>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
