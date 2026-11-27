import { cookies } from "next/headers";
import { getRequestLocale } from "@/lib/i18n-server";
import { redirect } from "next/navigation";
import { getTranslations } from "@/lib/i18n";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { fetchMe, fetchPublicMaintenance } from "@/lib/api";
import {
  handleAuthorizationError,
  redirectIfMaintenanceActive,
} from "@/lib/auth-guard";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";
import { PaymentFlowProvider } from "@/components/cabinet/payments/payment-flow-provider";
import { CabinetHeader } from "@/components/cabinet/header";
import { PageFadeIn } from "@/components/cabinet/page-fade-in";
import { TelegramMiniAppSessionGuard } from "@/components/cabinet/telegram-mini-app-session-guard";
import { MaintenanceNotice } from "@/components/cabinet/maintenance-notice";

export default async function CabinetLayout({ children }: { children: React.ReactNode }) {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;

  if (!session) {
    redirect("/login");
  }

  const lang = await getRequestLocale();
  const t = getTranslations(lang);

  const [profile, maintenance] = await Promise.all([
    fetchMe(token!, lang).catch(handleAuthorizationError),
    fetchPublicMaintenance(lang).catch(() => null),
  ]);
  const isAdmin = hasPermission(session.permissions, ADMIN_PERMISSION);
  await redirectIfMaintenanceActive(Boolean(maintenance?.active), isAdmin);

  return (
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
  );
}
