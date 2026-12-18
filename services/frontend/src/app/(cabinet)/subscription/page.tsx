import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations, type Translations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchSubscription,
  fetchPlans,
  fetchDevices,
  fetchMe,
  fetchExchangeRate,
  fetchBalancePaymentMethods,
  fetchTelegramCommunityOfferStatus,
  type CabinetDevice,
} from "@/lib/api";
import { handleAuthorizationError, handleOptionalCabinetSectionError } from "@/lib/auth-guard";
import { Button } from "@/components/ui/button";
import { PlanPicker } from "@/components/cabinet/subscription/plan-picker";
import { SubscriptionOverview } from "@/components/cabinet/subscription/subscription-overview";
import { SubscriptionLinkSection } from "@/components/cabinet/subscription/subscription-link-section";
import { SubscriptionPaused } from "@/components/cabinet/subscription/subscription-paused";
import { loadPersonalPlanCatalog } from "@/lib/subscription-catalog";
import { resolveRenewalCatalog } from "@/lib/subscription-renewal";
import { giftHoldStatus, subscriptionFreeze } from "@/lib/subscription-display";
import { GiftHoldNotice } from "@/components/cabinet/gift-hold-notice";

export default async function SubscriptionPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).subscription;
  const trafficResetDay = new Date().getUTCDate();

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [subscription, devicesResult, exchangeRate] = await Promise.all([
    fetchSubscription(token, lang).catch(handleOptionalCabinetSectionError),
    fetchDevices(token).catch(handleOptionalCabinetSectionError),
    fetchExchangeRate(token).catch(() => null),
  ]);
  if (!subscription) {
    return <SubscriptionUnavailable t={t} />;
  }

  const freeze = subscriptionFreeze(subscription);
  const giftHold = giftHoldStatus(subscription);
  if (freeze) {
    const profile = await fetchMe(token, lang).catch(handleAuthorizationError);
    return (
      <SubscriptionPaused
        subscription={subscription}
        freeze={freeze}
        balance={profile?.balance ?? null}
        t={t}
        lang={lang}
        usdRubRate={exchangeRate?.usd_rub_rate ?? null}
      />
    );
  }

  if (subscription.subscription_status === "inactive") {
    const [plans, basePlans, profile, exchangeRate, paymentMethods, communityOffer] = await Promise.all([
      fetchPlans(token, lang).catch(async (err) => {
        await handleAuthorizationError(err);
        return [];
      }),
      fetchPlans(null, lang).catch(() => []),
      fetchMe(token, lang).catch(handleAuthorizationError),
      fetchExchangeRate(token).catch(() => null),
      fetchBalancePaymentMethods(token).catch(() => []),
      fetchTelegramCommunityOfferStatus(token).catch(async (err) => {
        await handleAuthorizationError(err);
        return null;
      }),
    ]);
    return (
      <div className="space-y-4">
        {giftHold && (
          <GiftHoldNotice
            status={giftHold}
            message={giftHold === "gift_paused" ? t.gift_hold_gift_paused : t.gift_hold_personal_period}
          />
        )}
        <PlanPicker
          plans={plans}
          basePlans={basePlans}
          balance={profile?.balance ?? "0.00"}
          paymentMethods={paymentMethods}
          t={t}
          lang={lang}
          usdRubRate={exchangeRate?.usd_rub_rate ?? null}
          communityOffer={communityOffer}
          telegramId={profile?.telegram_id ?? null}
          trafficResetDay={trafficResetDay}
        />
      </div>
    );
  }

  const devices: CabinetDevice[] | null = devicesResult;
  const [catalog, basePlans, profile, paymentMethods, communityOffer] = await Promise.all([
    loadPersonalPlanCatalog(token, lang),
    fetchPlans(null, lang).catch(() => []),
    fetchMe(token, lang).catch(handleAuthorizationError),
    fetchBalancePaymentMethods(token).catch(() => []),
    fetchTelegramCommunityOfferStatus(token).catch(async (err) => {
      await handleAuthorizationError(err);
      return null;
    }),
  ]);
  const renewal = resolveRenewalCatalog(subscription, catalog);
  const renewalPlan = renewal.renewalPlan;
  const renewalBasePlan = renewalPlan ? basePlans.find((plan) => plan.id === renewalPlan.id) ?? null : null;

  return (
    <div className="space-y-6">
      <SubscriptionOverview
        subscription={subscription}
        t={t}
        lang={lang}
        usdRubRate={exchangeRate?.usd_rub_rate ?? null}
        renewalPlan={renewalPlan}
        renewalPlanUnavailable={renewal.renewalPlanUnavailable}
        renewalCatalogFailed={renewal.catalogFailed}
        renewalBasePlan={renewalBasePlan}
        renewalPeriodId={renewal.periodId}
        renewalCarriedAddonQuantity={renewal.carriedAddonQuantity}
        communityOffer={communityOffer}
        telegramId={profile?.telegram_id ?? null}
        balance={profile?.balance ?? "0.00"}
        paymentMethods={paymentMethods}
      />
      <SubscriptionLinkSection
        devices={devices}
        initialUrl={subscription.subscription_url}
        subscription={subscription}
        renewalPlan={renewalPlan}
        renewalPeriodId={renewal.periodId}
        usdRubRate={exchangeRate?.usd_rub_rate ?? null}
        t={t}
        lang={lang}
      />
    </div>
  );
}

function SubscriptionUnavailable({ t }: { t: Translations["subscription"] }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-20">
      <p className="text-sm text-muted-foreground mb-5 max-w-sm">{t.unavailable}</p>
      <form>
        <Button type="submit" variant="secondary">
          {t.retry}
        </Button>
      </form>
    </div>
  );
}
