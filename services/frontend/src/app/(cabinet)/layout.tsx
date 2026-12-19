import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { fetchMe, fetchPublicMaintenance, fetchTurnstileConfig } from "@/lib/api";
import {
  handleAuthorizationError,
  redirectIfMaintenanceActive,
} from "@/lib/auth-guard";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";
import { sanitizeReturnPath } from "@/lib/return-path";
import {
  TURNSTILE_CLEARANCE_COOKIE_NAME,
  TURNSTILE_TELEGRAM_MINI_APP_CONTEXT,
} from "@/lib/turnstile";
import { INTERNAL_CLIENT_CONTEXT_HEADER } from "@/lib/request-forwarding";
import { PaymentFlowProvider } from "@/components/cabinet/payments/payment-flow-provider";
import { CabinetHeader } from "@/components/cabinet/header";
import { PageFadeIn } from "@/components/cabinet/page-fade-in";
import { TelegramMiniAppSessionGuard } from "@/components/cabinet/telegram-mini-app-session-guard";
import { MaintenanceNotice } from "@/components/cabinet/maintenance-notice";
import { TurnstileProvider } from "@/components/security/turnstile-provider";

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default async function CabinetLayout({ children }: { children: React.ReactNode }) {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;

  if (!session) {
    redirect("/login");
  }

  const lang = await getRequestLocale();
  const t = getTranslations(lang);

  const [turnstileConfig, profile, maintenance] = await Promise.all([
    fetchTurnstileConfig().catch(() => null),
    fetchMe(token!, lang).catch(handleAuthorizationError),
    fetchPublicMaintenance(lang).catch(() => null),
  ]);

  const requestHeaders = await headers();
  const isTelegramMiniApp = requestHeaders.get(INTERNAL_CLIENT_CONTEXT_HEADER)
    === TURNSTILE_TELEGRAM_MINI_APP_CONTEXT;
  const clearance = (await cookies()).get(TURNSTILE_CLEARANCE_COOKIE_NAME);
  const shouldGatePage = turnstileConfig?.enabled
    && turnstileConfig.mode === "always"
    && !clearance
    && (!isTelegramMiniApp || turnstileConfig.telegram_mini_app_enabled === true);
  if (shouldGatePage) {
    const rawPathname = requestHeaders.get("x-twentur-pathname");
    let returnPath = "/dashboard";
    if (rawPathname) {
      try {
        returnPath = sanitizeReturnPath(decodeURIComponent(rawPathname));
      } catch {
        returnPath = "/dashboard";
      }
    }
    redirect(`/turnstile?return=${encodeURIComponent(returnPath)}`);
  }

  const isAdmin = hasPermission(session.permissions, ADMIN_PERMISSION);
  await redirectIfMaintenanceActive(Boolean(maintenance?.active), isAdmin);

  return (
    <TurnstileProvider initialConfig={turnstileConfig} t={t.turnstile}>
      <TelegramMiniAppSessionGuard sessionTelegramId={profile?.telegram_id ?? null} t={t.boot}>
        <PaymentFlowProvider lang={lang}>
          <CabinetHeader
            t={t.nav}
            notificationsT={t.notifications}
            commonT={t.common}
            lang={lang}
            isAdmin={isAdmin}
            maintenanceActive={Boolean(maintenance?.active)}
            initialMuted={profile?.notifications_muted ?? false}
          />
          <main className="flex-1 pt-14 pb-24 lg:pb-0">
            {maintenance?.active && <MaintenanceNotice status={maintenance} lang={lang} t={t.service_unavailable} />}
            <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8">
              <PageFadeIn>{children}</PageFadeIn>
            </div>
          </main>
        </PaymentFlowProvider>
      </TelegramMiniAppSessionGuard>
    </TurnstileProvider>
  );
}
