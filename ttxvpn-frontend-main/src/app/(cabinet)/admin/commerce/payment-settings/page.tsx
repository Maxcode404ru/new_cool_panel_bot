import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPaymentSettings } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { PaymentSettingsPanel } from "@/components/cabinet/admin/payment-settings/payment-settings-panel";

export default async function PaymentSettingsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const settings = await fetchAdminPaymentSettings(token).catch(handleAuthorizationError);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_payment_settings}</h1>
      <PaymentSettingsPanel initialSettings={settings} lang={lang} t={t.admin_payment_settings} />
    </div>
  );
}
