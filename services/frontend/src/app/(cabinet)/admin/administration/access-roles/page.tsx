import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { hasPermission } from "@/lib/permissions";
import { isAdminPermissionDeniedDetail } from "@/lib/admin-section-permissions";
import { BackendError, fetchAdminCampaigns, fetchAdminEmployeeRoles, fetchAdminEmployees } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { EmployeesPanel } from "@/components/cabinet/admin/employees/employees-panel";

export default async function AccessRolesPage() {
  await requirePagePermission("admin.employees", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang);

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }
  const session = await verifySession(token);
  const canViewCampaigns = session ? hasPermission(session.permissions, "admin.marketing.campaigns") : false;

  // A stale JWT can still name a permission the backend row no longer has.
  // That is a forbidden section state, not an expired session.
  let forbidden = false;
  function sectionError(err: unknown): null | Promise<null> {
    if (err instanceof BackendError && err.status === 403 && isAdminPermissionDeniedDetail(err.detail)) {
      forbidden = true;
      return null;
    }
    return handleAuthorizationError(err);
  }
  // Campaign scope is optional for this page: a stale JWT may name a campaign
  // permission the backend row no longer grants. Leave the campaign list empty
  // instead of presenting the whole staff section as forbidden.
  function campaignsError(err: unknown): null | Promise<null> {
    if (err instanceof BackendError && err.status === 403 && isAdminPermissionDeniedDetail(err.detail)) {
      return null;
    }
    return handleAuthorizationError(err);
  }

  const [employees, catalog, campaigns] = await Promise.all([
    fetchAdminEmployees(token).catch(sectionError),
    fetchAdminEmployeeRoles(token).catch(sectionError),
    canViewCampaigns ? fetchAdminCampaigns(token).catch(campaignsError) : Promise.resolve(null),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin_staff.heading}</h1>
      <EmployeesPanel
        employees={employees}
        catalog={catalog}
        campaigns={campaigns}
        forbidden={forbidden}
        lang={lang}
        t={t.admin_staff}
      />
    </div>
  );
}
