import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminCampaigns, fetchAdminCampaignCapabilities, fetchAdminPlans, fetchAdminPrivileges } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { CampaignsPanel } from "@/components/cabinet/admin/campaigns/campaigns-panel";

export default async function AdCampaignsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_campaigns;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [campaigns, capabilities, plans, privileges] = await Promise.all([
    fetchAdminCampaigns(token).catch(handleAuthorizationError),
    fetchAdminCampaignCapabilities(token).catch(handleAuthorizationError),
    fetchAdminPlans(token).catch(handleAuthorizationError),
    fetchAdminPrivileges(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_ad_campaigns}</h1>
      <CampaignsPanel campaigns={campaigns} capabilities={capabilities} plans={plans} privileges={privileges} lang={lang} t={t} />
    </div>
  );
}
