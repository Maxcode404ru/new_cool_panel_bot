import { Info } from "lucide-react";
import { formatRub } from "@/lib/format";
import type { Translations } from "@/lib/i18n";
import type { ReferralSummary } from "@/lib/api";
import { Card } from "@/components/ui/card";

interface TermsCardProps {
  summary: ReferralSummary;
  t: Translations["referrals"];
}

export function TermsCard({ summary, t }: TermsCardProps) {
  const percent = summary.cashback_percent ?? "10";
  const minTopup = summary.min_topup_for_bonus;
  const referrerBonus = summary.referrer_bonus_amount;
  const referredBonus = summary.referred_bonus_amount;

  return (
    <Card>
      <div className="flex items-center gap-2 text-sm font-semibold mb-3">
        <Info size={18} className="text-muted-foreground" />
        {t.terms_heading}
      </div>
      <ul className="space-y-1.5 text-sm text-muted-foreground list-disc list-inside">
        <li>
          {t.terms_cashback_prefix} <span className="text-foreground font-medium">{percent}%</span>{" "}
          {t.terms_cashback_suffix}
        </li>
        {minTopup && referrerBonus && referredBonus && (
          <li>
            {t.terms_bonus_prefix} <span className="text-foreground font-medium">{formatRub(minTopup)}</span>{" "}
            {t.terms_bonus_middle}{" "}
            <span className="text-foreground font-medium">{formatRub(referrerBonus)}</span>{" "}
            {t.terms_bonus_and}{" "}
            <span className="text-foreground font-medium">{formatRub(referredBonus)}</span>{" "}
            {t.terms_bonus_suffix}
          </li>
        )}
      </ul>
    </Card>
  );
}
