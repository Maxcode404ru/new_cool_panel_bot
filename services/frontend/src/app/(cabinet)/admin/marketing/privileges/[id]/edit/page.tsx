import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect, notFound } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPrivilege, fetchAdminPlans } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { PrivilegeForm } from "@/components/cabinet/admin/privileges/privilege-form";

interface EditPrivilegePageProps {
  params: Promise<{ id: string }>;
}

export default async function EditPrivilegePage({ params: paramsPromise }: EditPrivilegePageProps) {
  await requirePagePermission("admin.marketing.privileges.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_privileges;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const params = await paramsPromise;
  const id = Number(params.id);
  if (!Number.isInteger(id)) {
    notFound();
  }

  const [privilege, plans] = await Promise.all([
    fetchAdminPrivilege(token, id).catch(handleAuthorizationError),
    fetchAdminPlans(token).catch(handleAuthorizationError),
  ]);

  if (!privilege) {
    notFound();
  }

  return <PrivilegeForm mode="edit" initialPrivilege={privilege} privilegeId={privilege.id} plans={plans} t={t} />;
}
