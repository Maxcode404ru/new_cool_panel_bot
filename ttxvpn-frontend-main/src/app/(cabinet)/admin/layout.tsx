import { requirePagePermission } from "@/lib/auth-guard";
import { ADMIN_PERMISSION } from "@/lib/permissions";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { AdminBackLink } from "@/components/cabinet/admin/admin-back-link";

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  await requirePagePermission(ADMIN_PERMISSION, "not-found");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin;
  return (
    <div className="space-y-4">
      <AdminBackLink label={t.back_to_admin_panel} />
      {children}
    </div>
  );
}
