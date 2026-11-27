import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminStatisticsOverview,
  fetchAdminNodes,
  fetchAdminWeeklyRevenue,
  fetchAdminEarningsStats,
  fetchAdminSubscriptionStats,
  fetchAdminPlanStats,
  fetchAdminTopReferrals,
  fetchAdminAdCampaignsStats,
} from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { OverviewCard } from "@/components/cabinet/admin/statistics/overview-card";
import { NodesSummaryCard } from "@/components/cabinet/admin/statistics/nodes-summary-card";
import { NodeList } from "@/components/cabinet/admin/statistics/node-list";
import { WeeklyRevenueCard } from "@/components/cabinet/admin/statistics/weekly-revenue-card";
import { SubscriptionStatsCard } from "@/components/cabinet/admin/statistics/subscription-stats-card";
import { PlanStatsTable } from "@/components/cabinet/admin/statistics/plan-stats-table";
import { TopReferralsCard } from "@/components/cabinet/admin/statistics/top-referrals-card";
import { TopAdCampaignsCard } from "@/components/cabinet/admin/statistics/top-ad-campaigns-card";
import { Card } from "@/components/ui/card";

export default async function StatisticsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_statistics;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [overview, nodes, weeklyRevenue, earnings, subscriptionStats, planStats, topByRevenue, topByCount, adCampaigns] =
    await Promise.all([
      fetchAdminStatisticsOverview(token).catch(handleAuthorizationError),
      fetchAdminNodes(token).catch(handleAuthorizationError),
      fetchAdminWeeklyRevenue(token).catch(handleAuthorizationError),
      fetchAdminEarningsStats(token).catch(handleAuthorizationError),
      fetchAdminSubscriptionStats(token).catch(handleAuthorizationError),
      fetchAdminPlanStats(token).catch(handleAuthorizationError),
      fetchAdminTopReferrals(token, "revenue").catch(handleAuthorizationError),
      fetchAdminTopReferrals(token, "count").catch(handleAuthorizationError),
      fetchAdminAdCampaignsStats(token).catch(handleAuthorizationError),
    ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <OverviewCard stats={overview} t={t} />
        <NodesSummaryCard stats={overview} t={t} />
      </div>

      <Card>
        <h2 className="text-base font-semibold mb-4">{t.nodes_list_heading}</h2>
        <NodeList nodes={nodes} lang={lang} t={t} />
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <WeeklyRevenueCard revenue={weeklyRevenue} allTime={earnings?.all_time ?? null} t={t} />
        <SubscriptionStatsCard stats={subscriptionStats} t={t} />
      </div>

      <PlanStatsTable stats={planStats} lang={lang} t={t} />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <TopReferralsCard byCount={topByCount} byRevenue={topByRevenue} t={t} />
        <TopAdCampaignsCard stats={adCampaigns} t={t} />
      </div>
    </div>
  );
}
