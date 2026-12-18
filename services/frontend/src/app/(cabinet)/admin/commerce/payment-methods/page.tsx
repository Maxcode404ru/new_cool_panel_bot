import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPaymentMethods } from "@/lib/api";
import { PaymentMethodsPanel } from "@/components/cabinet/admin/payment-methods/payment-methods-panel";

export default async function PaymentMethodsPage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const methods = token ? await fetchAdminPaymentMethods(token).catch(() => null) : null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_payment_methods}</h1>
      <PaymentMethodsPanel initialMethods={methods} t={t.admin_payment_methods} />
    </div>
  );
}
