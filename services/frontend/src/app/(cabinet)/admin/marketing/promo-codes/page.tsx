import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPromoCodes } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { PromoCodeList } from "@/components/cabinet/admin/promo-codes/promo-code-list";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

export default async function PromoCodesPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_promo_codes;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const promoCodes = await fetchAdminPromoCodes(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_promo_codes}</h1>
        <Can permission="admin.marketing.promos.manage">
          <Link
            href="/admin/marketing/promo-codes/new"
            className={buttonVariants({ variant: "primary", size: "sm" })}
          >
            {t.create_button}
          </Link>
        </Can>
      </div>

      <PromoCodeList promoCodes={promoCodes} lang={lang} t={t} />
    </div>
  );
}
