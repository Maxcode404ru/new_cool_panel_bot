import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { getRequestLocale } from "@/lib/i18n-server";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminSubscriptionAbuse,
  type SubscriptionAbuseAlertList,
} from "@/lib/api";
import { redirectIfAuthorizationError } from "@/lib/auth-guard";
import {
  parseSubscriptionAbusePage,
  parseSubscriptionAbuseStatus,
} from "@/lib/subscription-abuse-query";
import { parseSecuritySection } from "@/lib/security-sections";
import { SecurityWorkspace } from "@/components/cabinet/admin/security/security-workspace";

interface SecurityPageProps {
  searchParams: Promise<{ section?: string; status?: string; page?: string }>;
}

export default async function SecurityPage({
  searchParams: searchParamsPromise,
}: SecurityPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const section = parseSecuritySection(searchParams.section);
  const status = parseSubscriptionAbuseStatus(searchParams.status);
  const page = parseSubscriptionAbusePage(searchParams.page);
  const result = await Promise.allSettled([
    fetchAdminSubscriptionAbuse(token, {
      status: status === "all" ? undefined : status,
      page,
      pageSize: 20,
    }),
  ]);
  await redirectIfAuthorizationError(result);

  const list: SubscriptionAbuseAlertList | null =
    result[0].status === "fulfilled" ? result[0].value : null;

  return (
    <SecurityWorkspace
      initialSection={section}
      list={list}
      statusFilter={status}
      lang={lang}
      t={t.admin_security}
      abuseT={t.admin_subscription_abuse}
    />
  );
}
