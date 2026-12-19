import { DeviceList } from "@/components/cabinet/subscription/device-list";
import { RegenerateLinkCard } from "@/components/cabinet/subscription/regenerate-link-card";
import type { Translations, Locale } from "@/lib/i18n";
import type { CabinetDevice, CabinetPlan, CabinetSubscription } from "@/lib/api";

interface SubscriptionLinkSectionProps {
  devices: CabinetDevice[] | null;
  initialUrl: string | null;
  subscription: CabinetSubscription;
  renewalPlan: CabinetPlan | null;
  renewalPeriodId: number | null;
  usdRubRate: string | null;
  t: Translations["subscription"];
  lang: Locale;
}

export function SubscriptionLinkSection({
  devices,
  initialUrl,
  subscription,
  renewalPlan,
  renewalPeriodId,
  usdRubRate,
  t,
  lang,
}: SubscriptionLinkSectionProps) {
  const management = subscription.subscription_status === "active"
    ? {
        currentLimit: subscription.device_limit,
        maxLimit: subscription.device_limit_max,
        addonCount: subscription.device_addon_count,
        pendingAddonCount: subscription.device_addon_pending_count,
        devicesConnected: subscription.devices_connected,
        renewalPlan,
        renewalPeriodId,
        renewalPrice: subscription.renewal_price,
        renewalDurationDays: subscription.renewal_duration_days,
        t,
        lang,
        usdRubRate,
      }
    : null;

  return (
    <>
      <DeviceList devices={devices} management={management} t={t} lang={lang} />
      <RegenerateLinkCard initialUrl={initialUrl} t={t} />
    </>
  );
}
