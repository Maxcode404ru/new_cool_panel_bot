"use client";

import { useEffect } from "react";
import { getTranslations, type Locale } from "@/lib/i18n";
import { ErrorPage } from "@/components/pages/error-page";
import { CabinetHeader } from "@/components/cabinet/header";

function getClientLocale(): Locale {
  const match = document.cookie.match(/(?:^|; )twentur_lang=([^;]+)/);
  return match?.[1] === "en" ? "en" : "ru";
}

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const lang = getClientLocale();
  const t = getTranslations(lang);
  return (
    <>
      {/* Client Component boundary — can't read the httpOnly session
          cookie here to derive isAdmin/notifications_muted like
          BoundaryHeader does for the server-rendered boundaries, so this
          seeds CabinetHeader with the non-admin/unmuted defaults; the
          notifications bell re-syncs its own state over SSE regardless. */}
      <CabinetHeader
        t={t.nav}
        notificationsT={t.notifications}
        commonT={t.common}
        lang={lang}
        isAdmin={false}
        initialMuted={false}
      />
      <main className="flex-1 pt-14 pb-24 lg:pb-0">
        <ErrorPage t={t.error} onRetry={reset} />
      </main>
    </>
  );
}
