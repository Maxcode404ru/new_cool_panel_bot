import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchPlans,
  fetchMe,
  fetchSubscription,
  fetchExchangeRate,
  fetchBalancePaymentMethods,
  fetchTelegramCommunityOfferStatus,
} from "@/lib/api";
import { handleAuthorizationError, handleOptionalCabinetSectionError } from "@/lib/auth-guard";
import { PlanCheckoutCard } from "@/components/cabinet/subscription/plan-checkout-card";
import { carriedAddonQuantityForPlan, resolveRenewalSelection } from "@/lib/subscription-renewal";
import { resolveSubscriptionPreselection } from "@/lib/subscription-selection";

interface ManageSubscriptionPageProps {
  searchParams: Promise<{
    renew?: string;
    plan_id?: string | string[];
    period_id?: string | string[];
  }>;
}

export default async function ManageSubscriptionPage({ searchParams: searchParamsPromise }: ManageSubscriptionPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).subscription;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const renewalRequested = searchParams.renew === "1";
  const trafficResetDay = new Date().getUTCDate();

  const [plans, publicPlans, profile, exchangeRate, paymentMethods, subscription, communityOffer] = await Promise.all([
    fetchPlans(token, lang).catch(async (err) => {
      await handleAuthorizationError(err);
      return [];
    }),
    fetchPlans(null, lang).catch(() => []),
    fetchMe(token, lang).catch(handleAuthorizationError),
    fetchExchangeRate(token).catch(() => null),
    fetchBalancePaymentMethods(token).catch(() => []),
    fetchSubscription(token, lang).catch(handleOptionalCabinetSectionError),
    fetchTelegramCommunityOfferStatus(token).catch(async (err) => {
      await handleAuthorizationError(err);
      return null;
    }),
  ]);
  const balance = profile?.balance ?? "0.00";
  const usdRubRate = exchangeRate?.usd_rub_rate ?? null;
  const renewal = renewalRequested ? resolveRenewalSelection(subscription, plans) : null;
  const renewalPlan = renewal?.plan && renewal.plan.plan_type === "periodic" && renewal.plan.periods.length > 0 ? renewal.plan : null;
  const preselection = renewalRequested ? null : resolveSubscriptionPreselection(searchParams, plans);

  return (
    <div className="space-y-6">
      <div className="text-center max-w-xl mx-auto">
        <h1 className="text-2xl font-bold tracking-tight mb-2">{t.manage_heading}</h1>
        <p className="text-sm text-muted-foreground">{t.manage_subtitle}</p>
      </div>

      {plans.length === 0 ? (
        <p className="text-sm text-muted-foreground text-center">{t.plans_unavailable}</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {plans.map((plan) => {
            const isRenewalPlan = renewalPlan?.id === plan.id;
            const isPreselectedPlan = preselection?.planId === plan.id;
            return (
              <PlanCheckoutCard
                key={plan.id}
                plan={plan}
                basePlan={publicPlans.find((basePlan) => basePlan.id === plan.id) ?? null}
                balance={balance}
                paymentMethods={paymentMethods}
                t={t}
                lang={lang}
                usdRubRate={usdRubRate}
                communityOffer={communityOffer}
                telegramId={profile?.telegram_id ?? null}
                trafficResetDay={trafficResetDay}
                autoOpen={isRenewalPlan || isPreselectedPlan}
                initialPeriodId={
                  isRenewalPlan
                    ? renewal?.periodId
                    : isPreselectedPlan
                      ? preselection?.periodId
                      : undefined
                }
                carriedAddonQuantity={carriedAddonQuantityForPlan(subscription, plan)}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
