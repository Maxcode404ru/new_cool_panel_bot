import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { fetchReferralSummary, fetchReferralInvited, fetchReferralOperations } from "@/lib/api";
import { redirectIfAuthorizationError } from "@/lib/auth-guard";
import { SummaryCards } from "@/components/cabinet/referrals/summary-cards";
import { LinkCard } from "@/components/cabinet/referrals/link-card";
import { TermsCard } from "@/components/cabinet/referrals/terms-card";
import { InvitedList } from "@/components/cabinet/referrals/invited-list";
import { OperationsList } from "@/components/cabinet/referrals/operations-list";

const PAGE_SIZE = 10;

function parsePage(raw: string | undefined): number {
  const parsed = Math.floor(Number(raw));
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
}

interface ReferralsPageProps {
  searchParams: Promise<{ invited_page?: string; ops_page?: string }>;
}

export default async function ReferralsPage({ searchParams: searchParamsPromise }: ReferralsPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).referrals;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  const searchParams = await searchParamsPromise;
  const invitedPage = parsePage(searchParams.invited_page);
  const opsPage = parsePage(searchParams.ops_page);

  const [summaryResult, invitedResult, operationsResult] = await Promise.allSettled([
    fetchReferralSummary(token),
    fetchReferralInvited(token, invitedPage, PAGE_SIZE),
    fetchReferralOperations(token, opsPage, PAGE_SIZE),
  ]);

  await redirectIfAuthorizationError([summaryResult, invitedResult, operationsResult]);

  if (summaryResult.status === "rejected") {
    return (
      <div className="py-20 text-center text-sm text-muted-foreground">{t.summary_unavailable}</div>
    );
  }

  const summary = summaryResult.value;
  const invited = invitedResult.status === "fulfilled" ? invitedResult.value : null;
  const operations = operationsResult.status === "fulfilled" ? operationsResult.value : null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.page_title}</h1>

      <SummaryCards summary={summary} t={t} />

      <LinkCard referralCode={summary.referral_code} codeKind={summary.referral_code_kind} t={t} />

      <TermsCard summary={summary} t={t} />

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-start">
        <InvitedList
          items={invited?.items ?? null}
          total={invited?.total ?? 0}
          page={invited?.page ?? invitedPage}
          pageSize={invited?.page_size ?? PAGE_SIZE}
          opsPage={opsPage}
          t={t}
          lang={lang}
        />
        <OperationsList
          items={operations?.items ?? null}
          total={operations?.total ?? 0}
          page={operations?.page ?? opsPage}
          pageSize={operations?.page_size ?? PAGE_SIZE}
          invitedPage={invitedPage}
          t={t}
          lang={lang}
        />
      </div>
    </div>
  );
}
