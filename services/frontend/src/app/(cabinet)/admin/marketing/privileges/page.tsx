import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPrivileges } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { PrivilegeList } from "@/components/cabinet/admin/privileges/privilege-list";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

export default async function PrivilegesPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_privileges;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const privileges = await fetchAdminPrivileges(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_privileges_program}</h1>
        <Can permission="admin.marketing.privileges.manage">
          <Link
            href="/admin/marketing/privileges/new"
            className={buttonVariants({ variant: "primary", size: "sm" })}
          >
            {t.create_button}
          </Link>
        </Can>
      </div>

      <PrivilegeList privileges={privileges} t={t} />
    </div>
  );
}
