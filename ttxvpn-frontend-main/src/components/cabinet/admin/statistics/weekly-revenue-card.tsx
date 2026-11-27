import { CalendarDays } from "lucide-react";
import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import type { AdminWeeklyRevenue } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface WeeklyRevenueCardProps {
  revenue: AdminWeeklyRevenue | null;
  allTime: string | null;
  t: Translations["admin_statistics"];
}

const WEEKDAYS: { key: keyof Omit<AdminWeeklyRevenue, "week_start">; labelKey: keyof Translations["admin_statistics"] }[] = [
  { key: "monday", labelKey: "weekday_monday" },
  { key: "tuesday", labelKey: "weekday_tuesday" },
  { key: "wednesday", labelKey: "weekday_wednesday" },
  { key: "thursday", labelKey: "weekday_thursday" },
  { key: "friday", labelKey: "weekday_friday" },
  { key: "saturday", labelKey: "weekday_saturday" },
  { key: "sunday", labelKey: "weekday_sunday" },
];

export function WeeklyRevenueCard({ revenue, allTime, t }: WeeklyRevenueCardProps) {
  return (
    <Card>
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-4">
        <CalendarDays size={18} />
        {t.weekly_revenue_heading}
      </div>
      {revenue === null ? (
        <p className="text-sm text-muted-foreground text-center py-6">{t.weekly_revenue_unavailable}</p>
      ) : (
        <div className="space-y-1.5">
          {WEEKDAYS.map(({ key, labelKey }) => (
            <div key={key} className="flex items-center justify-between text-sm">
              <span className="text-muted-foreground">{t[labelKey]}</span>
              <span className="font-semibold">{formatRub(revenue[key])}</span>
            </div>
          ))}
          {allTime !== null && (
            <div className="flex items-center justify-between text-sm pt-2 mt-2 border-t border-border">
              <span className="text-muted-foreground">{t.weekly_revenue_all_time_label}</span>
              <span className="font-bold text-accent-bright">{formatRub(allTime)}</span>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
