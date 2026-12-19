import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { BackendError, fetchAdminPayment, fetchMePayment, type PaymentDetail } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { ADMIN_PERMISSION, hasPermission } from "@/lib/permissions";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { ownerPaymentDetail } from "@/lib/payment-response";
import { isInternalPaymentOperation } from "@/lib/internal-payment";
import { parsePaymentUuid, paymentPagePath } from "@/lib/payment-page";
import { PaymentPageClient } from "@/components/cabinet/payments/payment-page-client";

export const dynamic = "force-dynamic";

interface PaymentPageProps {
  params: Promise<{ paymentUuid: string }>;
}

export default async function PaymentPage({ params }: PaymentPageProps) {
  // Payment pages are addressed only by UUID; numeric IDs are a plain 404.
  const paymentUuid = parsePaymentUuid((await params).paymentUuid);
  if (paymentUuid === null) notFound();

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  if (!token || !session) {
    redirect(`/login?next=${encodeURIComponent(paymentPagePath(paymentUuid))}`);
  }

  const isAdmin = hasPermission(session.permissions, ADMIN_PERMISSION);
  const lang = await getRequestLocale();
  let payment: PaymentDetail;
  try {
    payment = isAdmin
      ? await fetchAdminPayment(token, paymentUuid)
      : ownerPaymentDetail(await fetchMePayment(token, paymentUuid));
  } catch (error) {
    await handleAuthorizationError(error);
    if (error instanceof BackendError && error.status === 404) notFound();
    return <PaymentUnavailable lang={lang} />;
  }
  if (isInternalPaymentOperation(payment)) notFound();
  return <PaymentPageClient payment={payment} paymentUuid={paymentUuid} lang={lang} />;
}

function PaymentUnavailable({ lang }: { lang: "ru" | "en" }) {
  const message = lang === "ru" ? "Не удалось загрузить данные платежа." : "Could not load payment details.";
  return (
    <div className="flex min-h-[calc(100vh-13.5rem)] w-full items-center justify-center lg:min-h-[calc(100vh-7.5rem)]">
      <section role="alert" className="w-full max-w-sm rounded-xl border border-border bg-muted/95 p-6 text-center text-sm text-muted-foreground">
        {message}
      </section>
    </div>
  );
}
