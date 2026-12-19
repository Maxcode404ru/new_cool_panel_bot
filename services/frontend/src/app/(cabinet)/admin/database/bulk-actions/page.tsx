import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlans, fetchAdminPrivileges, fetchAdminCampaigns } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { BulkActionsPanel } from "@/components/cabinet/admin/bulk-actions/bulk-actions-panel";

export default async function BulkActionsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_bulk_actions;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [plans, privileges, campaigns] = await Promise.all([
    fetchAdminPlans(token).catch(handleAuthorizationError),
    fetchAdminPrivileges(token).catch(handleAuthorizationError),
    fetchAdminCampaigns(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_bulk_actions}</h1>
      <BulkActionsPanel plans={plans} privileges={privileges} campaigns={campaigns} t={t} />
    </div>
  );
}
