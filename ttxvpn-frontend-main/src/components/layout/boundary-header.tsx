import { cookies } from "next/headers";
import { SESSION_COOKIE_NAME, verifySession } from "@/lib/session";
import { fetchMe } from "@/lib/api";
import { handleAuthorizationError } from "@/lib/auth-guard";
import { hasPermission, ADMIN_PERMISSION } from "@/lib/permissions";
import { CabinetHeader } from "@/components/cabinet/header";
import { PublicHeader } from "@/components/layout/public-header";
import { fetchPublicBranding } from "@/lib/api/branding";
import { TelegramMiniAppSessionGuard } from "@/components/cabinet/telegram-mini-app-session-guard";
import type { Translations, Locale } from "@/lib/i18n";

interface BoundaryHeaderProps {
  lang: Locale;
  t: Translations;
}

export async function BoundaryHeader({ lang, t }: BoundaryHeaderProps) {
  const token = (await cookies()).get(SESSION_COOKIE_NAME)?.value;
  const session = token ? await verifySession(token) : null;
  if (!session) {
    const branding = await fetchPublicBranding();
    return <PublicHeader lang={lang} t={t} branding={{ name: branding.name, logoUrl: branding.logo_url }} />;
  }

  const profile = await fetchMe(token!, lang).catch(handleAuthorizationError);

  return (
    <TelegramMiniAppSessionGuard
      sessionTelegramId={profile?.telegram_id ?? null}
      t={t.boot}
      loading={<div className="h-14" aria-hidden />}
    >
      <CabinetHeader
        t={t.nav}
        notificationsT={t.notifications}
        commonT={t.common}
        lang={lang}
        isAdmin={session ? hasPermission(session.permissions, ADMIN_PERMISSION) : false}
        initialMuted={profile?.notifications_muted ?? false}
      />
    </TelegramMiniAppSessionGuard>
  );
}
