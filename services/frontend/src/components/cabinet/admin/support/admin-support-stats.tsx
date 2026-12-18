import { Inbox, ListChecks, Timer, Users, Star } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { formatDuration } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminSupportStats } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface AdminSupportStatsPanelProps {
  stats: AdminSupportStats | null;
  t: Translations["admin_support"];
  lang: Locale;
}

function categoryLabel(t: Translations["admin_support"], category: string): string {
  if (category === "all") return t.filter_category_all;
  const key = `category_${category}` as keyof Translations["admin_support"];
  return (t[key] as string | undefined) ?? category;
}

export function AdminSupportStatsPanel({ stats, t, lang }: AdminSupportStatsPanelProps) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card padding="sm">
          <div className="flex items-center gap-2 text-sm text-muted-foreground mb-2">
            <Inbox size={16} />
            {t.stats_open_heading}
          </div>
          <div className="text-2xl font-bold">
            {stats === null ? "—" : stats.open_count.toLocaleString("ru-RU")}
          </div>
        </Card>

        <div className="bg-muted/90 border border-border border-dashed rounded-xl p-4">
          <div className="flex items-center gap-2 text-sm text-muted-foreground mb-2">
            <Users size={16} />
            {t.stats_by_employee_heading}
          </div>
          <Badge variant="muted">{t.stats_roadmap_badge}</Badge>
          <p className="text-xs text-muted-foreground mt-2">{t.stats_by_employee_hint}</p>
        </div>

        <div className="bg-muted/90 border border-border border-dashed rounded-xl p-4 sm:col-span-2 lg:col-span-2">
          <div className="flex items-center gap-2 text-sm text-muted-foreground mb-2">
            <Star size={16} />
            {t.stats_rating_heading}
          </div>
          <Badge variant="muted">{t.stats_roadmap_badge}</Badge>
          <p className="text-xs text-muted-foreground mt-2">{t.stats_rating_hint}</p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
            <ListChecks size={18} />
            {t.stats_created_heading}
          </div>
          {stats === null ? (
            <p className="text-sm text-muted-foreground text-center py-6">{t.stats_unavailable}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm min-w-[420px]">
                <thead>
                  <tr className="text-left text-xs text-muted-foreground border-b border-border">
                    <th className="pb-2 pr-2 font-medium">{t.stats_col_category}</th>
                    <th className="pb-2 px-2 font-medium text-right">{t.stats_col_today}</th>
                    <th className="pb-2 px-2 font-medium text-right">{t.stats_col_week}</th>
                    <th className="pb-2 pl-2 font-medium text-right">{t.stats_col_month}</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.created.map((row) => (
                    <tr key={row.category} className="border-b border-border/50 last:border-0">
                      <td className={`py-2 pr-2 ${row.category === "all" ? "font-semibold" : "text-muted-foreground"}`}>
                        {categoryLabel(t, row.category)}
                      </td>
                      <td className="py-2 px-2 text-right font-semibold">{row.today.toLocaleString("ru-RU")}</td>
                      <td className="py-2 px-2 text-right text-muted-foreground">{row.week.toLocaleString("ru-RU")}</td>
                      <td className="py-2 pl-2 text-right text-muted-foreground">{row.month.toLocaleString("ru-RU")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card>
          <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
            <Timer size={18} />
            {t.stats_response_time_heading}
          </div>
          {stats === null ? (
            <p className="text-sm text-muted-foreground text-center py-6">{t.stats_unavailable}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm min-w-[320px]">
                <thead>
                  <tr className="text-left text-xs text-muted-foreground border-b border-border">
                    <th className="pb-2 pr-2 font-medium">{t.stats_col_category}</th>
                    <th className="pb-2 pl-2 font-medium text-right">{t.stats_col_avg_response}</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.response_time.map((row) => (
                    <tr key={row.category} className="border-b border-border/50 last:border-0">
                      <td className={`py-2 pr-2 ${row.category === "all" ? "font-semibold" : "text-muted-foreground"}`}>
                        {categoryLabel(t, row.category)}
                      </td>
                      <td className="py-2 pl-2 text-right font-semibold">
                        {row.avg_response_seconds === null ? (
                          <span className="text-muted-foreground font-normal">—</span>
                        ) : (
                          formatDuration(row.avg_response_seconds, lang)
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
