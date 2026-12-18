import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect, notFound } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlan, fetchAdminSquads, fetchAdminPrivileges } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { PlanForm } from "@/components/cabinet/admin/plans/plan-form";

interface EditPlanPageProps {
  params: Promise<{ id: string }>;
}

export default async function EditPlanPage({ params: paramsPromise }: EditPlanPageProps) {
  await requirePagePermission("admin.commerce.plans.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_plans;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const params = await paramsPromise;
  const id = Number(params.id);
  if (!Number.isInteger(id)) {
    notFound();
  }

  const [plan, squads, privileges] = await Promise.all([
    fetchAdminPlan(token, id).catch(handleAuthorizationError),
    fetchAdminSquads(token).catch(handleAuthorizationError),
    fetchAdminPrivileges(token).catch(handleAuthorizationError),
  ]);

  if (!plan) {
    notFound();
  }

  return (
    <PlanForm
      mode="edit"
      planType={plan.plan_type}
      initialPlan={plan}
      planId={plan.id}
      squads={squads}
      privileges={privileges}
      t={t}
    />
  );
}
