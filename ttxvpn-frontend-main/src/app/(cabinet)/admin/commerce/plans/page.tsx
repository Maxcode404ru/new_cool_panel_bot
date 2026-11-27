import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlans } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { PlanList } from "@/components/cabinet/admin/plans/plan-list";
import { buttonVariants } from "@/components/ui/button-variants";

export default async function CommercePlansPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_plans;
  const titleT = getTranslations(lang).admin;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const plans = await fetchAdminPlans(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{titleT.btn_plans}</h1>
        <Link
          href="/admin/commerce/plans/new"
          className={buttonVariants({ variant: "primary", size: "sm" })}
        >
          {t.create_button}
        </Link>
      </div>

      <PlanList plans={plans} lang={lang} t={t} />
    </div>
  );
}
