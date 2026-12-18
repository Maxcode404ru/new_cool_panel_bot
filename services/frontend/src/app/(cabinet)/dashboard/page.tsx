import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchMe,
  fetchReferralSummary,
  fetchSubscription,
  fetchExchangeRate,
  fetchPublicMaintenance,
  type CabinetProfile,
  type ReferralSummary,
  type CabinetSubscription,
} from "@/lib/api";
import { formatCurrency } from "@/lib/format";
import { handleOptionalCabinetSectionError, redirectIfAuthorizationError } from "@/lib/auth-guard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { UserInfoCard } from "@/components/cabinet/user-info-card";
import { SubscriptionSummaryCard } from "@/components/cabinet/subscription-summary-card";
import { BalanceActionCard } from "@/components/cabinet/dashboard/balance-action-card";
import { ReferralStatCard } from "@/components/cabinet/dashboard/referral-stat-card";

export default async function DashboardPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).dashboard;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }
  const [profileResult, referralResult, subscriptionResult, exchangeRateResult, maintenanceResult] = await Promise.allSettled([
    fetchMe(token, lang),
    fetchReferralSummary(token),
    fetchSubscription(token, lang).catch(handleOptionalCabinetSectionError),
    fetchExchangeRate(token),
    fetchPublicMaintenance(lang),
  ]);

  await redirectIfAuthorizationError([profileResult, referralResult, subscriptionResult]);

  if (profileResult.status === "rejected") {
    return <DashboardUnavailable t={t} />;
  }

  const profile: CabinetProfile = profileResult.value;
  const referral: ReferralSummary | null =
    referralResult.status === "fulfilled" ? referralResult.value : null;
  const subscription: CabinetSubscription | null =
    subscriptionResult.status === "fulfilled" ? subscriptionResult.value : null;
  const usdRubRate = exchangeRateResult.status === "fulfilled" ? exchangeRateResult.value.usd_rub_rate : null;
  const maintenanceLocked =
    maintenanceResult.status === "fulfilled" &&
    maintenanceResult.value.active;

  const displayName = [profile.first_name, profile.last_name].filter(Boolean).join(" ") || profile.username || "—";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight mb-2">
          {t.welcome}, {displayName}!
        </h1>
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          {t.privilege_label}
          <Badge variant="accent">{profile.privilege_name}</Badge>
        </div>
      </div>

      <SubscriptionSummaryCard
        subscription={subscription}
        t={t}
        lang={lang}
        maintenanceLocked={maintenanceLocked}
        autopayEnabled={profile.autopay_enabled}
        usdRubRate={usdRubRate}
      />

      <UserInfoCard profile={profile} t={t} lang={lang} maintenanceLocked={maintenanceLocked} />

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <BalanceActionCard
          label={t.balance_label}
          value={formatCurrency(profile.balance, lang, usdRubRate)}
          t={t}
          promoT={getTranslations(lang).promo_activate}
          lang={lang}
          maintenanceLocked={maintenanceLocked}
        />
        <ReferralStatCard
          label={t.referrals_label}
          value={referral ? String(referral.referrals_count) : "—"}
          subValue={referral ? `+${formatCurrency(referral.cashback_total, lang, usdRubRate)}` : undefined}
          referralCode={referral?.referral_code ?? null}
          t={t}
          maintenanceLocked={maintenanceLocked}
        />
      </div>
    </div>
  );
}

function DashboardUnavailable({ t }: { t: ReturnType<typeof getTranslations>["dashboard"] }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-20">
      <p className="text-sm text-muted-foreground mb-5 max-w-sm">{t.error}</p>
      <form>
        <Button type="submit" variant="secondary">
          {t.retry}
        </Button>
      </form>
    </div>
  );
}
