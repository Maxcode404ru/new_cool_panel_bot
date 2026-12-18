import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPlans } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { NewPromoCodeFlow } from "@/components/cabinet/admin/promo-codes/new-promo-code-flow";

export default async function NewPromoCodePage() {
  await requirePagePermission("admin.marketing.promos.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_promo_codes;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const plans = await fetchAdminPlans(token).catch(handleAuthorizationError);

  return <NewPromoCodeFlow plans={plans} t={t} />;
}
