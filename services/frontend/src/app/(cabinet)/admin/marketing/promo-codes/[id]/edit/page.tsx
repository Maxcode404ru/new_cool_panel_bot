import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect, notFound } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPromoCode, fetchAdminPlans } from "@/lib/api";
import { handleAuthorizationError, requirePagePermission } from "@/lib/auth-guard";
import { PromoCodeForm } from "@/components/cabinet/admin/promo-codes/promo-code-form";

interface EditPromoCodePageProps {
  params: Promise<{ id: string }>;
}

export default async function EditPromoCodePage({ params: paramsPromise }: EditPromoCodePageProps) {
  await requirePagePermission("admin.marketing.promos.manage", "forbidden");
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_promo_codes;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const params = await paramsPromise;
  const id = Number(params.id);
  if (!Number.isInteger(id)) {
    notFound();
  }

  const [promo, plans] = await Promise.all([
    fetchAdminPromoCode(token, id).catch(handleAuthorizationError),
    fetchAdminPlans(token).catch(handleAuthorizationError),
  ]);

  if (!promo) {
    notFound();
  }

  return (
    <PromoCodeForm mode="edit" promoType={promo.promo_type} initialPromo={promo} promoId={promo.id} plans={plans} t={t} />
  );
}
