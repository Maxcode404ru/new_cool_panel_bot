import { Server, Smartphone } from "lucide-react";
import { formatBytes, formatCurrency, formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetPlan, CabinetSubscription, CabinetTelegramCommunityOfferStatus, PublicPaymentMethod } from "@/lib/api";
import { CountdownTimer } from "@/components/cabinet/subscription/countdown-timer";
import { SubscriptionRenewalActions } from "@/components/cabinet/subscription/subscription-renewal-actions";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { GiftHoldNotice } from "@/components/cabinet/gift-hold-notice";
import { currentPlanLabel, giftHoldStatus, trafficResetAt } from "@/lib/subscription-display";

interface SubscriptionOverviewProps {
  subscription: CabinetSubscription;
  t: Translations["subscription"];
  lang: Locale;
  usdRubRate: string | null;
  renewalPlan: CabinetPlan | null;
  renewalPlanUnavailable?: boolean;
  renewalCatalogFailed?: boolean;
  renewalBasePlan: CabinetPlan | null;
  renewalPeriodId: number | null;
  renewalCarriedAddonQuantity: number;
  communityOffer: CabinetTelegramCommunityOfferStatus | null;
  telegramId: number | null;
  balance: string;
  paymentMethods: PublicPaymentMethod[];
}

export function SubscriptionOverview({
  subscription,
  t,
  lang,
  usdRubRate,
  renewalPlan,
  renewalPlanUnavailable = false,
  renewalCatalogFailed = false,
  renewalBasePlan,
  renewalPeriodId,
  renewalCarriedAddonQuantity,
  communityOffer,
  telegramId,
  balance,
  paymentMethods,
}: SubscriptionOverviewProps) {
  const {
    subscription_status,
    subscription_expires_at,
    traffic_limit_bytes,
    traffic_used_bytes,
    device_limit,
    device_addon_pending_count,
    devices_connected,
    squads,
    renewal_price,
    renewal_duration_days,
    renewal_plan_price,
    renewal_device_addon_price,
  } = subscription;

  const active = subscription_status === "active";
  const giftHold = giftHoldStatus(subscription);
  const unlimited = traffic_limit_bytes === null;
  const resetAt = trafficResetAt(subscription);
  const percent = !unlimited && traffic_limit_bytes > 0
    ? Math.min(100, Math.round((traffic_used_bytes / traffic_limit_bytes) * 100))
    : 0;

  return (
    <Card>
      <div className="mb-6 flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 mb-2">
            <span className={`w-1.5 h-1.5 rounded-full ${active ? "bg-green-500" : "bg-accent-bright"}`} />
            <span className="text-xs font-bold tracking-wide text-muted-foreground">
              {active ? t.status_active : t.status_expired}
            </span>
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
        {subscription_expires_at && (
          <div className="text-right shrink-0">
            <div className="text-[10px] font-bold tracking-widest text-muted-foreground mb-1">
              {active ? t.countdown_label : t.expiry_label}
            </div>
            <div className="text-sm font-semibold">
              {active ? (
                <CountdownTimer expiresAt={subscription_expires_at} dayLabel={t.countdown_day} />
              ) : (
                formatDate(subscription_expires_at, lang)
              )}
            </div>
            {active && (
              <div className="text-xs text-muted-foreground mt-0.5">
                {formatDate(subscription_expires_at, lang)}
              </div>
            )}
          </div>
        )}
      </div>

      {giftHold && (
        <GiftHoldNotice
          status={giftHold}
          message={giftHold === "gift_paused" ? t.gift_hold_gift_paused : t.gift_hold_personal_period}
          className="mb-4"
        />
      )}

      <div className="mb-1 flex items-center justify-between text-sm">
        <span className="text-muted-foreground">{t.traffic_title}</span>
        <span className="font-semibold">
          {unlimited
            ? `${formatBytes(traffic_used_bytes)} / ${t.plan_unlimited}`
            : `${formatBytes(traffic_used_bytes)} / ${formatBytes(traffic_limit_bytes)}`}
        </span>
      </div>
      <div className={`h-1.5 rounded-full bg-border overflow-hidden ${resetAt ? "mb-2" : "mb-6"}`}>
        <div
          className="h-full rounded-full bg-gradient-accent transition-[width]"
          style={{ width: unlimited ? "100%" : `${percent}%` }}
        />
      </div>
      {resetAt && (
        <p className="mb-6 text-xs text-muted-foreground">
          {t.traffic_reset_next_label.replace("{date}", formatDate(resetAt, lang))}
        </p>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="bg-background/40 border border-border rounded-lg p-4 flex items-center justify-between">
          <span className="flex items-center gap-2 text-sm text-muted-foreground">
            <Smartphone size={18} />
            {t.devices_label}
          </span>
          <span className="text-sm font-semibold">
            {devices_connected} {t.devices_suffix} {device_limit}
          </span>
        </div>
        <div className="bg-background/40 border border-border rounded-lg p-4">
          <span className="flex items-center gap-2 text-sm text-muted-foreground mb-2">
            <Server size={18} />
            {t.squads_heading}
          </span>
          {squads && squads.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {squads.map((squad) => (
                <span key={squad.id} className="text-xs px-2 py-1 rounded-md bg-muted border border-border">
                  {squad.name}
                </span>
              ))}
            </div>
          ) : (
            <span className="text-xs text-muted-foreground">{t.squads_empty}</span>
          )}
        </div>
      </div>

      {active && renewal_price && (
        <div className="mt-5 pt-4 border-t border-border/60">
          <div className="flex items-center justify-between text-xs text-muted-foreground mb-1.5">
            <span>{t.renewal_section_label}</span>
            {renewal_duration_days && (
              <span>
                {renewal_duration_days} {t.countdown_day}
              </span>
            )}
          </div>
          <div className="space-y-0.5">
            {renewal_plan_price && (
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>{t.quote_plan_price_label}</span>
                <span className="text-foreground">{formatCurrency(renewal_plan_price, lang, usdRubRate)}</span>
              </div>
            )}
            {renewal_device_addon_price && parseFloat(renewal_device_addon_price) > 0 && (
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>{t.quote_addon_price_label}</span>
                <span className="text-foreground">{formatCurrency(renewal_device_addon_price, lang, usdRubRate)}</span>
              </div>
            )}
            <div className="flex justify-between text-sm font-semibold pt-0.5">
              <span>{t.quote_total_label}</span>
              <span>{formatCurrency(renewal_price, lang, usdRubRate)}</span>
            </div>
          </div>
          {device_addon_pending_count !== null && device_addon_pending_count !== undefined && (
            <p className="text-xs text-accent-bright mt-1.5">
              {t.renewal_pending_decrease_prefix} <span className="font-medium">{device_addon_pending_count}</span>{" "}
              {t.renewal_pending_decrease_suffix}
            </p>
          )}
        </div>
      )}

      {renewalCatalogFailed ? (
        <div className="mt-5 rounded-lg border border-border bg-background/40 px-3 py-2.5">
          <p className="text-xs text-muted-foreground" role="note">{t.renewal_catalog_unavailable_notice}</p>
          <form className="mt-3">
            <Button type="submit" variant="secondary" size="sm">
              {t.retry}
            </Button>
          </form>
        </div>
      ) : (
        <>
          {active && renewalPlanUnavailable && (
            <p className="mt-5 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-xs text-muted-foreground" role="note">
              {t.renewal_plan_unavailable_notice}
            </p>
          )}

          <div className="flex items-center justify-center sm:justify-end mt-5 pt-4 border-t border-border/60">
            <SubscriptionRenewalActions
              plan={renewalPlan}
              basePlan={renewalBasePlan}
              periodId={renewalPeriodId}
              carriedAddonQuantity={renewalCarriedAddonQuantity}
              communityOffer={communityOffer}
              telegramId={telegramId}
              balance={balance}
              paymentMethods={paymentMethods}
              t={t}
              lang={lang}
              usdRubRate={usdRubRate}
            />
          </div>
        </>
      )}
    </Card>
  );
}
