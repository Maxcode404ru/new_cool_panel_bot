import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminBroadcasts, fetchAdminCampaigns, fetchAdminPrivileges } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { BroadcastsPanel } from "@/components/cabinet/admin/broadcasts/broadcasts-panel";

export default async function NewsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_broadcasts;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [broadcasts, campaigns, privileges] = await Promise.all([
    fetchAdminBroadcasts(token).catch(handleAuthorizationError),
    fetchAdminCampaigns(token).catch(handleAuthorizationError),
    fetchAdminPrivileges(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_news}</h1>
      <BroadcastsPanel broadcasts={broadcasts} campaigns={campaigns} privileges={privileges} lang={lang} t={t} />
    </div>
  );
}
