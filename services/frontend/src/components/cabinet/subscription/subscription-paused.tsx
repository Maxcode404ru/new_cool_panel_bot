import Link from "next/link";
import { formatCurrency, formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetSubscription } from "@/lib/api";
import { currentPlanLabel, giftHoldStatus, type SubscriptionFreeze } from "@/lib/subscription-display";
import { buttonVariants } from "@/components/ui/button-variants";
import { Card } from "@/components/ui/card";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { GiftHoldNotice } from "@/components/cabinet/gift-hold-notice";

interface SubscriptionPausedProps {
  subscription: CabinetSubscription;
  freeze: SubscriptionFreeze;
  balance: string | null;
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
}

export function SubscriptionPaused({ subscription, freeze, balance, t, lang, usdRubRate }: SubscriptionPausedProps) {
  const giftHold = giftHoldStatus(subscription);
  return (
    <Card>
      <div className="mb-4 flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 mb-2">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />
            <span className="text-xs font-bold tracking-wide text-muted-foreground">{t.status_paused}</span>
          </div>
          <h1 className="min-w-0 text-lg font-bold sm:text-2xl">
            <PlanName
              name={currentPlanLabel(subscription) ?? "—"}
              planId={subscription.current_plan_id}
              iconRevision={subscription.current_plan_icon_revision}
              className="whitespace-nowrap sm:whitespace-normal"
            />
          </h1>
        </div>
        <div className="text-right shrink-0">
          <div className="text-[10px] font-bold tracking-widest text-muted-foreground mb-1">
            {t.paused_remaining_label}
          </div>
          <div className="text-sm font-semibold">
            {freeze.remainingDays} {t.countdown_day}
          </div>
        </div>
      </div>

      <p className="mb-4 max-w-2xl text-sm text-muted-foreground">{t.paused_description}</p>

      {giftHold && (
        <GiftHoldNotice
          status={giftHold}
          message={giftHold === "gift_paused" ? t.gift_hold_gift_paused : t.gift_hold_personal_period}
          className="mb-4 max-w-2xl"
        />
      )}

      <div className="mb-6 space-y-1.5 text-sm">
        <div className="flex justify-between gap-4">
          <span className="text-muted-foreground">{t.paused_since_label}</span>
          <span className="font-medium">{formatDate(freeze.frozenAt, lang)}</span>
        </div>
        {balance !== null && (
          <div className="flex justify-between gap-4">
            <span className="text-muted-foreground">{t.paused_balance_label}</span>
            <span className="font-semibold text-accent-bright">{formatCurrency(balance, lang, usdRubRate)}</span>
          </div>
        )}
      </div>

      <Link href="/balance" className={buttonVariants({ variant: "primary", size: "sm", className: "w-full sm:w-auto" })}>
        {t.paused_topup_button}
      </Link>
    </Card>
  );
}
