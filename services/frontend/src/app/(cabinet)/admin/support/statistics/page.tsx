import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminSupportStats } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { AdminSupportStatsPanel } from "@/components/cabinet/admin/support/admin-support-stats";

export default async function AdminSupportStatisticsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_support;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const stats = await fetchAdminSupportStats(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.stats_page_title}</h1>
      <AdminSupportStatsPanel stats={stats} t={t} lang={lang} />
    </div>
  );
}
