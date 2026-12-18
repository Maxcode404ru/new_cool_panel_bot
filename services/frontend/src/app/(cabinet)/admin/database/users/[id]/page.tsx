import { cookies, headers } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import {
  fetchAdminUserDetail,
  fetchAdminUserReferralSettings,
  fetchAdminPlans,
  fetchAdminUserConnectionInfo,
  fetchAdminUserDevices,
  fetchAdminUserSubscriptionRequests,
  fetchAdminUserBalance,
  fetchAdminPrivileges,
  fetchAdminCampaigns,
} from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { DetailSidebar, type UserDetailTab } from "@/components/cabinet/admin/users/detail/sidebar";
import { InfoTab } from "@/components/cabinet/admin/users/detail/info-tab";
import { SubscriptionTab } from "@/components/cabinet/admin/users/detail/subscription-tab";
import { ReferralSettingsCard } from "@/components/cabinet/admin/users/detail/referral-settings-card";
import { AdminUserBalanceTab } from "@/components/cabinet/admin/users/detail/balance-tab";
import { PlaceholderPage } from "@/components/cabinet/placeholder-page";
import { Card } from "@/components/ui/card";
import { formatAdminUserDisplayName } from "@/lib/admin-user-display";

const VALID_TABS: UserDetailTab[] = ["info", "subscription", "balance", "referrals", "activity"];

function parseTab(raw: string | undefined): UserDetailTab {
  return VALID_TABS.includes(raw as UserDetailTab) ? (raw as UserDetailTab) : "info";
}

function parsePage(raw: string | undefined): number {
  const parsed = Math.floor(Number(raw));
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
}

interface UserDetailPageProps {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ tab?: string; req_page?: string }>;
}

export default async function UserDetailPage({ params: paramsPromise, searchParams: searchParamsPromise }: UserDetailPageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang).admin_users;
  const placeholderT = getTranslations(lang).placeholder;

  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) {
    redirect("/login");
  }

  // Already verified once in proxy.ts for this same request — reuse the
  // forwarded subject instead of re-running jwtVerify just to compare ids.
  const callerUid = (await headers()).get("x-twentur-uid");

  const params = await paramsPromise;
  const id = Number(params.id);
  if (!Number.isInteger(id)) {
    redirect("/admin/database/users");
  }

  const searchParams = await searchParamsPromise;
  const tab = parseTab(searchParams.tab);
  const wantsSubscriptionData = tab === "subscription";
  const reqPage = parsePage(searchParams.req_page);

  const wantsInfoData = tab === "info";
  const wantsReferralData = tab === "referrals";

  const [user, subscriptionResults, privileges, campaigns, referralSettings, balanceData] = await Promise.all([
    fetchAdminUserDetail(token!, id).catch(handleAuthorizationError),
    wantsSubscriptionData
      ? Promise.all([
          fetchAdminPlans(token!).catch(handleAuthorizationError),
          fetchAdminUserConnectionInfo(token!, id).catch(handleAuthorizationError),
          fetchAdminUserDevices(token!, id).catch(handleAuthorizationError),
          fetchAdminUserSubscriptionRequests(token!, id, reqPage).catch(handleAuthorizationError),
        ])
      : Promise.resolve(null),
    wantsInfoData ? fetchAdminPrivileges(token!).catch(handleAuthorizationError) : Promise.resolve(null),
    wantsInfoData ? fetchAdminCampaigns(token!).catch(handleAuthorizationError) : Promise.resolve(null),
    wantsReferralData ? fetchAdminUserReferralSettings(token!, id).catch(handleAuthorizationError) : Promise.resolve(null),
    tab === "balance"
      ? fetchAdminUserBalance(token!, id, { status: "all", page: 1, pageSize: 20 }).catch(handleAuthorizationError)
      : Promise.resolve(null),
  ]);

  let subscriptionData: {
    plans: Awaited<ReturnType<typeof fetchAdminPlans>> | null;
    connection: Awaited<ReturnType<typeof fetchAdminUserConnectionInfo>> | null;
    devices: Awaited<ReturnType<typeof fetchAdminUserDevices>> | null;
    requests: Awaited<ReturnType<typeof fetchAdminUserSubscriptionRequests>> | null;
  } | null = null;

  if (user && subscriptionResults) {
    const [plans, connection, devices, requests] = subscriptionResults;
    subscriptionData = { plans, connection, devices, requests };
  }

  const displayName = user ? formatAdminUserDisplayName(user) : "—";

  return (
    <div className="space-y-6">
      <div>
        <Link
          href="/admin/database/users"
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors mb-2"
        >
          <ChevronLeft size={14} />
          {t.detail_back_button}
        </Link>
        <h1 className="text-2xl font-bold tracking-tight">
          {displayName}
          {user?.username && <span className="text-muted-foreground font-normal"> · @{user.username}</span>}
        </h1>
      </div>

      {user === null ? (
        <Card>
          <p className="text-sm text-muted-foreground">{t.detail_unavailable}</p>
        </Card>
      ) : (
        <div className="flex flex-col lg:flex-row gap-6">
          <DetailSidebar userId={id} active={tab} t={t} />
          <div className="flex-1 min-w-0">
            {tab === "info" && (
              <InfoTab
                user={user}
                lang={lang}
                t={t}
                isSelf={callerUid === String(user.telegram_id)}
                privileges={privileges}
                campaigns={campaigns}
              />
            )}
            {tab === "subscription" && subscriptionData && (
              <SubscriptionTab
                user={user}
                plans={subscriptionData.plans}
                connection={subscriptionData.connection}
                devices={subscriptionData.devices}
                requests={subscriptionData.requests}
                lang={lang}
                t={t}
              />
            )}
            {tab === "referrals" && (
              <ReferralSettingsCard userId={id} initialSettings={referralSettings} lang={lang} t={t} />
            )}
            {tab === "balance" && (
              <AdminUserBalanceTab userId={id} initialBalance={user.balance} initialData={balanceData} lang={lang} t={t} />
            )}
            {tab === "activity" && (
              <PlaceholderPage title={t[`detail_tab_${tab}`]} t={placeholderT} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
