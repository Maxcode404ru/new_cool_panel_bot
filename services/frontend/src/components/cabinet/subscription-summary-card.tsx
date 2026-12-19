import Link from "next/link";
import { daysUntil, formatBytes, formatCurrency, formatDate } from "@/lib/format";
import { buttonVariants } from "@/components/ui/button-variants";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetSubscription } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ASSETS } from "@/lib/assets";
import { MaintenanceActionLink } from "@/components/cabinet/dashboard/maintenance-action-link";
import { PlanName } from "@/components/cabinet/subscription/plan-name";
import { GiftHoldNotice } from "@/components/cabinet/gift-hold-notice";
import { currentPlanLabel, giftHoldStatus, subscriptionFreeze, trafficResetAt } from "@/lib/subscription-display";

interface SubscriptionSummaryCardProps {
  subscription: CabinetSubscription | null;
  t: Translations["dashboard"];
  lang: Locale;
  maintenanceLocked: boolean;
  autopayEnabled: boolean;
  usdRubRate: number | string | null;
}

const STATUS_PILL_CLASS = "shrink-0";

export function SubscriptionSummaryCard({
  subscription,
  t,
  lang,
  maintenanceLocked,
  autopayEnabled,
  usdRubRate,
}: SubscriptionSummaryCardProps) {
  const freeze = subscriptionFreeze(subscription);
  const giftHold = giftHoldStatus(subscription);
  const active = subscription?.subscription_status === "active" && !freeze;
  const expired = subscription?.subscription_status === "expired" && !freeze;
  const remainingDays =
    active && subscription?.subscription_expires_at ? daysUntil(subscription.subscription_expires_at) : null;
  const devicesConnected = subscription?.devices_connected ?? 0;
  const deviceLimit = subscription?.device_limit ?? 0;
  const renewalPrice = subscription?.renewal_price;
  const trafficReset = active ? trafficResetAt(subscription) : null;
  const trafficPercent =
    active && subscription
      ? subscription.traffic_limit_bytes === null
        ? 100
        : subscription.traffic_limit_bytes > 0
          ? Math.min(100, Math.round((subscription.traffic_used_bytes / subscription.traffic_limit_bytes) * 100))
          : 0
      : 0;
  const trafficUsage =
    !active || !subscription
      ? "—"
      : subscription.traffic_limit_bytes === null
        ? `${formatBytes(subscription.traffic_used_bytes)} / ${t.traffic_unlimited}`
        : `${formatBytes(subscription.traffic_used_bytes)} / ${formatBytes(subscription.traffic_limit_bytes)}`;
  const autopayStatus = autopayEnabled ? t.autopay_enabled : t.autopay_disabled;
  const planName = currentPlanLabel(subscription);
  const planTitle = planName ?? (active || expired || freeze || giftHold ? t.plan_absent : t.plan_none_title);

  return (
    <Card className="flex flex-col">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <img src={ASSETS.dashboardPlan} alt="" width={24} height={24} className="h-6 w-6 shrink-0 object-contain theme-adaptive-icon" />
          <h2 className="text-base font-semibold">{t.subscription_info_heading}</h2>
          {active ? (
            <Badge className={`${STATUS_PILL_CLASS} border-green-500/30 bg-green-500/10 text-green-500`}>
              {t.status_active}
            </Badge>
          ) : freeze ? (
            <Badge className={`${STATUS_PILL_CLASS} border-amber-500/30 bg-amber-500/10 text-amber-500`}>
              {t.paused_label}
            </Badge>
          ) : expired ? (
            <Badge variant="accent" className={STATUS_PILL_CLASS}>
              {t.expired_label}
            </Badge>
          ) : (
            <Badge className={STATUS_PILL_CLASS}>{t.status_not_connected}</Badge>
          )}
        </div>

        {active && remainingDays !== null && (
          <div className="shrink-0 text-right">
            <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
              {t.remaining_label}
            </div>
            <div className="text-3xl font-bold leading-none">
              {remainingDays}
              <span className="ml-1.5 text-sm font-medium text-muted-foreground">{t.expires_days}</span>
            </div>
          </div>
        )}

        {freeze && (
          <div className="shrink-0 text-right">
            <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
              {t.saved_days_label}
            </div>
            <div className="text-3xl font-bold leading-none">
              {freeze.remainingDays}
              <span className="ml-1.5 text-sm font-medium text-muted-foreground">{t.expires_days}</span>
            </div>
          </div>
        )}
      </div>

      {giftHold && (
        <GiftHoldNotice
          status={giftHold}
          message={giftHold === "gift_paused" ? t.gift_hold_gift_paused : t.gift_hold_personal_period}
          className="mt-3"
        />
      )}

      <div className="mt-4 min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-2 text-lg font-bold sm:text-2xl">
          <PlanName
            name={planTitle}
            planId={subscription?.current_plan_id}
            iconRevision={subscription?.current_plan_icon_revision}
          />
        </div>

        {active && subscription ? (
          <>
            <p className="mt-1 text-sm text-muted-foreground">
              {t.expires_label}: {subscription.subscription_expires_at ? formatDate(subscription.subscription_expires_at, lang) : "—"}
            </p>

            <div className="mt-4">
              <div className="flex items-center justify-between gap-4 text-sm">
                <span className="text-muted-foreground">{t.traffic_label}</span>
                <span className="font-medium">{trafficUsage}</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
                <div
                  className="h-full rounded-full bg-gradient-accent transition-[width]"
                  style={{ width: `${trafficPercent}%` }}
                />
              </div>
              {trafficReset && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {t.traffic_reset_next_label.replace("{date}", formatDate(trafficReset, lang))}
                </p>
              )}
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
              <span>
                <span className="text-muted-foreground">{t.devices_label}: </span>
                <span className="font-medium">
                  {devicesConnected} {t.devices_connected} {deviceLimit}
                </span>
              </span>
              <span>
                <span className="text-muted-foreground">{t.cost_label}: </span>
                <span className="font-medium">{renewalPrice ? formatCurrency(renewalPrice, lang, usdRubRate) : "—"}</span>
              </span>
              <Link
                href="/profile"
                aria-label={`${t.autopay_label}: ${autopayStatus}`}
                className="inline-flex items-center gap-1.5 rounded-md transition-opacity hover:opacity-75 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <span className={`h-1.5 w-1.5 rounded-full ${autopayEnabled ? "bg-green-500" : "bg-accent-bright"}`} />
                <span className="text-muted-foreground">{t.autopay_label}:</span>
                <span className={`font-medium ${autopayEnabled ? "text-green-500" : "text-accent-bright"}`}>
                  {autopayStatus}
                </span>
              </Link>
            </div>
          </>
        ) : freeze && subscription ? (
          <>
            <p className="mt-1 text-sm text-muted-foreground">
              <span className="text-muted-foreground">{t.paused_since_label}: </span>
              {formatDate(freeze.frozenAt, lang)}
            </p>
            <p className="mt-4 max-w-2xl text-sm text-muted-foreground">{t.plan_paused_hint}</p>
          </>
        ) : expired && subscription ? (
          <>
            <p className="mt-1 text-sm text-muted-foreground">
              {t.expired_on_label}: {subscription.subscription_expires_at ? formatDate(subscription.subscription_expires_at, lang) : "—"}
            </p>
            <p className="mt-4 max-w-2xl text-sm text-muted-foreground">{t.plan_expired_hint}</p>
            {renewalPrice && (
              <p className="mt-3 text-sm">
                <span className="text-muted-foreground">{t.cost_label}: </span>
                <span className="font-medium">{formatCurrency(renewalPrice, lang, usdRubRate)}</span>
              </p>
            )}
          </>
        ) : (
          <>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.plan_none_hint}</p>
            <ol className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-3">
              {[t.onboarding_choose, t.onboarding_pay, t.onboarding_connect].map((step, index) => (
                <li
                  key={step}
                  className="flex items-center gap-2.5 rounded-lg border border-border bg-background/40 px-3 py-2.5 text-sm"
                >
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-accent/30 bg-accent/15 text-xs font-semibold text-accent-bright">
                    {index + 1}
                  </span>
                  {step}
                </li>
              ))}
            </ol>
          </>
        )}
      </div>

      {active ? (
        <div className="mt-5 flex flex-col gap-2 border-t border-border/60 pt-4 sm:flex-row sm:justify-end">
          <MaintenanceActionLink
            href="/subscription/connect"
            disabled={maintenanceLocked}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full sm:w-auto" })}
          >
            {t.connect_device_button}
          </MaintenanceActionLink>
          <MaintenanceActionLink
            href="/subscription"
            disabled={maintenanceLocked}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full sm:w-auto" })}
          >
            {t.manage_plan_button}
          </MaintenanceActionLink>
        </div>
      ) : freeze ? (
        <div className="mt-5 flex border-t border-border/60 pt-4">
          <MaintenanceActionLink
            href="/balance"
            disabled={maintenanceLocked}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full sm:ml-auto sm:w-auto" })}
          >
            {t.balance_topup_button}
          </MaintenanceActionLink>
        </div>
      ) : expired ? (
        <div className="mt-5 flex border-t border-border/60 pt-4">
          <MaintenanceActionLink
            href="/subscription/manage?renew=1"
            disabled={maintenanceLocked}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full sm:ml-auto sm:w-auto" })}
          >
            {t.renew_plan_button}
          </MaintenanceActionLink>
        </div>
      ) : (
        <div className="mt-5 flex border-t border-border/60 pt-4">
          <MaintenanceActionLink
            href="/subscription"
            disabled={maintenanceLocked}
            className={buttonVariants({ variant: "primary", size: "sm", className: "w-full sm:ml-auto sm:w-auto" })}
          >
            {t.choose_plan_button}
          </MaintenanceActionLink>
        </div>
      )}
    </Card>
  );
}
