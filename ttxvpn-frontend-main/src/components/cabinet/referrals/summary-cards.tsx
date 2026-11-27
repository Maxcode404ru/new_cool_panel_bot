import Link from "next/link";
import { Users, Percent } from "lucide-react";
import { EarningsToggleCard } from "@/components/cabinet/referrals/earnings-toggle-card";
import type { Translations } from "@/lib/i18n";
import type { ReferralSummary } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface SummaryCardsProps {
  summary: ReferralSummary;
  t: Translations["referrals"];
}

export function SummaryCards({ summary, t }: SummaryCardsProps) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
      <Card>
        <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
          <Users size={18} />
          {t.referrals_count_heading}
        </div>
        <div className="text-3xl font-bold mb-1">{summary.referrals_count}</div>
        <div className="text-xs text-muted-foreground">
          {t.active_count_prefix} {summary.referrals_active_count}
        </div>
      </Card>

      <EarningsToggleCard
        today={summary.earnings_today}
        month={summary.earnings_month}
        allTime={summary.earnings_all_time}
        t={t}
      />

      <Card className="flex h-full flex-col">
        <div className="flex items-center gap-2 text-sm text-muted-foreground mb-3">
          <Percent size={18} />
          {t.percent_heading}
        </div>
        <div className="text-3xl font-bold">{summary.cashback_percent}%</div>
        <Link
          href="/support?category=partnership"
          className={buttonVariants({ variant: "secondary", size: "sm", className: "mt-4 w-full" })}
        >
          {t.increase_percent_button}
        </Link>
      </Card>
    </div>
  );
}
