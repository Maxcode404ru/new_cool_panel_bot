import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlans } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { PrivilegeForm } from "@/components/cabinet/admin/privileges/privilege-form";

export default async function NewPrivilegePage() {
  await requirePagePermission("admin.marketing.privileges.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_privileges;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const plans = await fetchAdminPlans(token).catch(handleAuthorizationError);

  return <PrivilegeForm mode="create" plans={plans} t={t} />;
}
