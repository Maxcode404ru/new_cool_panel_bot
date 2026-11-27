import { Layers } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminPlanStat } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface PlanStatsTableProps {
  stats: AdminPlanStat[] | null;
  lang: Locale;
  t: Translations["admin_statistics"];
}

export function PlanStatsTable({ stats, lang, t }: PlanStatsTableProps) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
        <Layers size={18} />
        {t.plan_stats_heading}
      </div>
      {stats === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.plan_stats_unavailable}</p>
      ) : stats.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.plan_stats_empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm min-w-[480px]">
            <thead>
              <tr className="text-left text-xs text-muted-foreground border-b border-border">
                <th className="pb-2 pr-2 font-medium">{t.col_plan_name}</th>
                <th className="pb-2 px-2 font-medium text-right">{t.col_active}</th>
                <th className="pb-2 px-2 font-medium text-right">{t.col_today}</th>
                <th className="pb-2 px-2 font-medium text-right">{t.col_week}</th>
                <th className="pb-2 pl-2 font-medium text-right">{t.col_month}</th>
              </tr>
            </thead>
            <tbody>
              {stats.map((plan) => (
                <tr key={plan.plan_id} className="border-b border-border/50 last:border-0">
                  <td className="py-2 pr-2 font-medium">
                    <span className="flex items-center gap-1.5">
                      {(lang === "ru" ? plan.name_ru : plan.name_en) || "—"}
                      {plan.is_trial && <Badge variant="muted">{t.trial_badge}</Badge>}
                    </span>
                  </td>
                  <td className="py-2 px-2 text-right font-semibold">{plan.active_count.toLocaleString("ru-RU")}</td>
                  <td className="py-2 px-2 text-right text-muted-foreground">{plan.new_today.toLocaleString("ru-RU")}</td>
                  <td className="py-2 px-2 text-right text-muted-foreground">{plan.new_week.toLocaleString("ru-RU")}</td>
                  <td className="py-2 pl-2 text-right text-muted-foreground">{plan.new_month.toLocaleString("ru-RU")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
