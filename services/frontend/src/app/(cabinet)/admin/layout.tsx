import { cookies } from "next/headers";
import { requirePagePermission } from "@/lib/auth-guard";
import { ADMIN_PERMISSION } from "@/lib/permissions";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { AdminBackLink } from "@/components/cabinet/admin/admin-back-link";
import { AdminPermissionsProvider } from "@/components/cabinet/admin/admin-permissions-provider";

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  await requirePagePermission(ADMIN_PERMISSION, "not-found");
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin;
  return (
    <AdminPermissionsProvider permissions={session?.permissions ?? []}>
      <div className="space-y-4">
        <AdminBackLink label={t.back_to_admin_panel} />
        {children}
      </div>
    </AdminPermissionsProvider>
  );
}
