import { formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { SubscriptionFreeze } from "@/lib/subscription-display";

interface FrozenSubscriptionDetailsProps {
  freeze: SubscriptionFreeze;
  planName: string | null;
  lang: Locale;
  t: Translations["admin_users"];
}

export function FrozenSubscriptionDetails({ freeze, planName, lang, t }: FrozenSubscriptionDetailsProps) {
  return (
    <div className="space-y-1.5 text-sm">
      <p className="text-amber-500">{t.detail_frozen_reason}</p>
      <div className="flex justify-between">
        <span className="text-muted-foreground">{t.detail_plan_label}</span>
        <span className="font-medium">{planName ?? "—"}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-muted-foreground">{t.detail_frozen_at_label}</span>
        <span className="font-medium">{formatDate(freeze.frozenAt, lang)}</span>
      </div>
      <div className="flex justify-between">
        <span className="text-muted-foreground">{t.detail_frozen_days_label}</span>
        <span className="font-medium">{freeze.remainingDays}</span>
      </div>
    </div>
  );
}
