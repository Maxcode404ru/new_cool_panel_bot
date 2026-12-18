import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { getTranslations, type Translations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { SESSION_COOKIE_NAME } from "@/lib/session";
import { BackendError, fetchConnectionGuide, fetchSubscription, type CabinetSubscription } from "@/lib/api";
import { handleOptionalCabinetSectionError } from "@/lib/auth-guard";
import { Button } from "@/components/ui/button";
import { ConnectionGuideView } from "@/components/cabinet/subscription/connection-guide-view";
import { asRecord, detectConnectionPlatform } from "@/lib/connection-guide";

type GuideError = "not_found" | "unavailable";

export default async function ConnectDevicePage() {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const guideT = t.subscription.connection_guide;
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  if (!token) redirect("/login");
  const userAgent = (await headers()).get("user-agent");

  let guide = null;
  let error: GuideError | null = null;
  let initialPlatformKey: string | null = null;
  let subscription: CabinetSubscription | null = null;
  const [guideResult, subscriptionResult] = await Promise.allSettled([
    fetchConnectionGuide(token, lang),
    fetchSubscription(token, lang),
  ]);

  if (guideResult.status === "fulfilled") {
    guide = guideResult.value;
    const config = asRecord(guide.config) ?? {};
    const platforms = asRecord(config.platforms) ?? {};
    initialPlatformKey = detectConnectionPlatform(Object.keys(platforms), userAgent);
  } else {
    await handleOptionalCabinetSectionError(guideResult.reason);
    error = guideResult.reason instanceof BackendError && guideResult.reason.status === 404 ? "not_found" : "unavailable";
  }

  if (subscriptionResult.status === "fulfilled") {
    subscription = subscriptionResult.value;
  } else {
    await handleOptionalCabinetSectionError(subscriptionResult.reason);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">{t.subscription.connect_guide_title}</h1>
      <p className="text-sm text-muted-foreground">{guideT.intro}</p>
      {guide ? (
        <ConnectionGuideView
          guide={guide}
          initialPlatformKey={initialPlatformKey}
          devicesConnected={subscription?.devices_connected ?? null}
          deviceLimit={subscription?.device_limit ?? null}
          t={t.subscription}
        />
      ) : (
        <GuideErrorState error={error ?? "unavailable"} t={guideT} />
      )}
    </div>
  );
}

function GuideErrorState({ error, t }: { error: GuideError; t: Translations["subscription"]["connection_guide"] }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-border bg-muted/90 px-6 py-16 text-center">
      <p className="mb-5 max-w-sm text-sm text-muted-foreground">{error === "not_found" ? t.not_found : t.unavailable}</p>
      <form>
        <Button type="submit" variant="secondary">
          {t.retry}
        </Button>
      </form>
    </div>
  );
}
