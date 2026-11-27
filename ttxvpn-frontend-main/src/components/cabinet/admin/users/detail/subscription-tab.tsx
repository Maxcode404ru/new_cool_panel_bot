import type { Translations, Locale } from "@/lib/i18n";
import type {
  AdminUserDetail,
  AdminPlan,
  AdminUserConnectionInfo,
  AdminUserDevice,
  AdminUserSubscriptionRequestsResponse,
} from "@/lib/api";
import { SubscriptionOverviewCard } from "@/components/cabinet/admin/users/detail/subscription-overview-card";
import { SubscriptionActionsCard } from "@/components/cabinet/admin/users/detail/subscription-actions-card";
import { LimitsEditorCard } from "@/components/cabinet/admin/users/detail/limits-editor-card";
import { AdminLinkCard } from "@/components/cabinet/admin/users/detail/admin-link-card";
import { ConnectionInfoCard } from "@/components/cabinet/admin/users/detail/connection-info-card";
import { AdminDeviceList } from "@/components/cabinet/admin/users/detail/admin-device-list";
import { RequestsHistoryCard } from "@/components/cabinet/admin/users/detail/requests-history-card";
import { Card } from "@/components/ui/card";

interface SubscriptionTabProps {
  user: AdminUserDetail;
  plans: AdminPlan[] | null;
  connection: AdminUserConnectionInfo | null;
  devices: AdminUserDevice[] | null;
  requests: AdminUserSubscriptionRequestsResponse | null;
  lang: Locale;
  t: Translations["admin_users"];
}

export function SubscriptionTab({ user, plans, connection, devices, requests, lang, t }: SubscriptionTabProps) {
  return (
    <div className="space-y-4">
      <SubscriptionOverviewCard user={user} lang={lang} t={t} />
      {plans !== null ? (
        <SubscriptionActionsCard userId={user.id} hasPlan={user.current_plan_name !== null} plans={plans} t={t} />
      ) : (
        <Card>
          <p className="text-sm text-muted-foreground">{t.detail_unavailable}</p>
        </Card>
      )}
      <LimitsEditorCard userId={user.id} t={t} />
      <AdminLinkCard userId={user.id} initialUrl={user.subscription_url} t={t} />
      <ConnectionInfoCard info={connection} lang={lang} t={t} />
      <AdminDeviceList userId={user.id} devices={devices} lang={lang} t={t} />
      <RequestsHistoryCard userId={user.id} data={requests} lang={lang} t={t} />
    </div>
  );
}
