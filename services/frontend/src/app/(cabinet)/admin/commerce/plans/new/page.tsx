import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminSquads, fetchAdminPrivileges } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { NewPlanFlow } from "@/components/cabinet/admin/plans/new-plan-flow";

export default async function NewPlanPage() {
  await requirePagePermission("admin.commerce.plans.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_plans;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const [squads, privileges] = await Promise.all([
    fetchAdminSquads(token).catch(handleAuthorizationError),
    fetchAdminPrivileges(token).catch(handleAuthorizationError),
  ]);

  return <NewPlanFlow squads={squads} privileges={privileges} t={t} />;
}
