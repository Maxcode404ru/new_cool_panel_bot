import { cookies } from "next/headers";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchAdminPaymentProviders } from "@/lib/api";
import { isAdminPaymentProvider } from "@/lib/admin-payment-provider-types";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { PaymentProvidersPanel } from "@/components/cabinet/admin/payment-providers/payment-providers-panel";

interface PaymentProvidersPageProps {
  searchParams: Promise<{ section?: string }>;
}

export default async function PaymentProvidersPage({ searchParams: searchParamsPromise }: PaymentProvidersPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const searchParams = await searchParamsPromise;
  const initialProvider = searchParams.section && isAdminPaymentProvider(searchParams.section)
    ? searchParams.section
    : "heleket";
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const providers = token ? await fetchAdminPaymentProviders(token).catch(handleAuthorizationError) : null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.admin.btn_payment_providers}</h1>
      <PaymentProvidersPanel initialProviders={providers} initialProvider={initialProvider} t={t.admin_payment_providers} />
    </div>
  );
}
