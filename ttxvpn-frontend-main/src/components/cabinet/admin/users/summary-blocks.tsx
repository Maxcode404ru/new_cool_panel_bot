import { Users, UserCheck, CreditCard, UserPlus, UserX } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import type { AdminUserDbSummary } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface SummaryBlocksProps {
  summary: AdminUserDbSummary | null;
  t: Translations["admin_users"];
}

function Block({
  icon: Icon,
  heading,
  children,
}: {
  icon: typeof Users;
  heading: string;
  children: React.ReactNode;
}) {
  return (
    <Card padding="sm">
      <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
        <Icon size={18} />
        {heading}
      </div>
      {children}
    </Card>
  );
}

export function SummaryBlocks({ summary, t }: SummaryBlocksProps) {
  if (summary === null) {
    return (
      <Card padding="sm">
        <p className="text-sm text-muted-foreground">{t.summary_unavailable}</p>
      </Card>
    );
  }

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
      <Block icon={Users} heading={t.summary_total}>
        <div className="text-2xl font-bold">{summary.total.toLocaleString("ru-RU")}</div>
      </Block>

      <Block icon={UserCheck} heading={t.summary_active}>
        <div className="text-2xl font-bold">{summary.active.toLocaleString("ru-RU")}</div>
      </Block>

      <Block icon={CreditCard} heading={t.summary_with_subscription}>
        <div className="text-2xl font-bold">{summary.with_subscription.toLocaleString("ru-RU")}</div>
      </Block>

      <Block icon={UserPlus} heading={t.summary_new_heading}>
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{t.summary_new_today}</span>
            <span className="font-semibold">{summary.new_today.toLocaleString("ru-RU")}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{t.summary_new_week}</span>
            <span className="font-semibold">{summary.new_week.toLocaleString("ru-RU")}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{t.summary_new_month}</span>
            <span className="font-semibold">{summary.new_month.toLocaleString("ru-RU")}</span>
          </div>
        </div>
      </Block>

      <Block icon={UserX} heading={t.summary_banned}>
        <div className="text-2xl font-bold text-accent-bright mb-1.5">
          {summary.banned.toLocaleString("ru-RU")}
        </div>
        <div className="flex items-center justify-between text-sm pt-1.5 border-t border-border/60">
          <span className="text-muted-foreground">{t.summary_bot_blocked}</span>
          <span className="font-semibold">{summary.bot_blocked.toLocaleString("ru-RU")}</span>
        </div>
      </Block>
    </div>
  );
}
