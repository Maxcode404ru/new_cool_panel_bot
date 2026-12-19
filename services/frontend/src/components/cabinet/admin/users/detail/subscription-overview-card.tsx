import { formatBytes, formatDate } from "@/lib/format";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminUserDetail } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { subscriptionFreeze } from "@/lib/subscription-display";
import { FrozenSubscriptionDetails } from "@/components/cabinet/admin/users/detail/frozen-subscription-details";

interface SubscriptionOverviewCardProps {
  user: AdminUserDetail;
  lang: Locale;
  t: Translations["admin_users"];
}

export function SubscriptionOverviewCard({ user, lang, t }: SubscriptionOverviewCardProps) {
  const active = user.subscription_status === "active";
  const unlimited = user.traffic_limit_bytes === null;
  const freeze = subscriptionFreeze(user);

  return (
    <Card>
      <div className="flex items-center gap-1.5 mb-3">
        <span className={`w-1.5 h-1.5 rounded-full ${active ? "bg-green-500" : freeze ? "bg-amber-500" : "bg-accent-bright"}`} />
        <span className="text-xs font-bold tracking-wide text-muted-foreground">
          {active
            ? t.detail_sub_status_active
            : freeze
              ? t.detail_sub_status_frozen
              : user.subscription_status === "expired" ? t.detail_sub_status_expired : t.detail_sub_status_inactive}
        </span>
      </div>
      {freeze ? (
        <FrozenSubscriptionDetails freeze={freeze} planName={user.current_plan_name} lang={lang} t={t} />
      ) : user.subscription_status === "inactive" ? (
        <p className="text-sm text-muted-foreground">{t.detail_subscription_none}</p>
      ) : (
        <div className="space-y-1.5 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_plan_label}</span>
            <span className="font-medium">{user.current_plan_name ?? "—"}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_expires_label}</span>
            <span className="font-medium">
              {user.subscription_expires_at ? formatDate(user.subscription_expires_at, lang) : "—"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_traffic_label}</span>
            <span className="font-medium">
              {formatBytes(user.traffic_used_bytes)} / {unlimited ? "∞" : formatBytes(user.traffic_limit_bytes as number)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">{t.detail_devices_label}</span>
            <span className="font-medium">
              {user.devices_connected} / {user.device_limit}
            </span>
          </div>
        </div>
      )}
    </Card>
  );
}
