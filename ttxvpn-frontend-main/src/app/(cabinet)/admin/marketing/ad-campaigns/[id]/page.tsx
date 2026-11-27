import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminCampaignCapabilities, fetchAdminCampaignStatistics, fetchAdminCampaigns } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { CampaignStatisticsPanel } from "@/components/cabinet/admin/campaigns/campaign-statistics-panel";

interface CampaignStatisticsPageProps {
  params: Promise<{ id: string }>;
}

export default async function CampaignStatisticsPage({ params }: CampaignStatisticsPageProps) {
  const { id: rawId } = await params;
  const campaignId = Number(rawId);
  if (!Number.isInteger(campaignId) || campaignId < 1) redirect("/admin/marketing/ad-campaigns");

  const lang = await getRequestLocale();
  const translations = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) redirect("/login");

  const [capabilities, campaigns] = await Promise.all([
    fetchAdminCampaignCapabilities(token).catch(handleAuthorizationError),
    fetchAdminCampaigns(token).catch(handleAuthorizationError),
  ]);
  const initialStats = (capabilities?.feature_version ?? 0) >= 1
    ? await fetchAdminCampaignStatistics(token, campaignId, { range: "all", timeZone: "UTC" }).catch(handleAuthorizationError)
    : null;
  const campaignCreatedAt = campaigns?.find((item) => item.id === campaignId)?.created_at ?? null;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{translations.admin.btn_ad_campaigns}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{initialStats?.campaign.name ?? translations.admin_campaigns.statistics_heading}</p>
      </div>
      <CampaignStatisticsPanel
        campaignId={campaignId}
        campaignCreatedAt={campaignCreatedAt}
        initialStats={initialStats}
        capabilities={capabilities}
        lang={lang}
        t={translations.admin_campaigns}
      />
    </div>
  );
}
