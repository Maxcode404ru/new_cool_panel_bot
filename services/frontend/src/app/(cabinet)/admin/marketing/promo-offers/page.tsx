import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { fetchAdminPlans, fetchAdminTelegramCommunityOffer } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { AdminSectionSidebar } from "@/components/cabinet/admin/admin-section-sidebar";
import { TelegramCommunityOfferForm } from "@/components/cabinet/admin/promo-offers/telegram-community-offer-form";
import { Card } from "@/components/ui/card";

export default async function PromoOffersPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) redirect("/login");

  const [offer, plans] = await Promise.all([
    fetchAdminTelegramCommunityOffer(token).catch(handleAuthorizationError),
    fetchAdminPlans(token).catch(handleAuthorizationError),
  ]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_promo_offers}</h1>
      <div className="flex flex-col lg:flex-row items-start gap-6">
        <AdminSectionSidebar
          ariaLabel={t.admin_promo_offers.sidebar_aria_label}
          items={[{
            href: "/admin/marketing/promo-offers",
            label: t.admin_promo_offers.community_section,
            icon: "users",
            active: true,
          }]}
        />
        <div className="relative min-w-0 w-full flex-1">
          {offer ? (
            <TelegramCommunityOfferForm initialOffer={offer} plans={plans} lang={lang} t={t.admin_promo_offers} />
          ) : (
            <Card><p className="text-sm text-muted-foreground" role="alert">{t.admin_promo_offers.fetch_error}</p></Card>
          )}
        </div>
      </div>
    </div>
  );
}
