import type { Metadata } from "next";
import { getTranslations } from "@/lib/i18n";
import { getRequestLocale } from "@/lib/i18n-server";
import { fetchTurnstileConfig } from "@/lib/api";
import { fetchPublicBranding } from "@/lib/api/branding";
import { sanitizeReturnPath } from "@/lib/return-path";
import { PublicHeader } from "@/components/layout/public-header";
import { TurnstileChallengePage } from "@/components/security/turnstile-challenge-page";

interface TurnstilePageProps {
  searchParams: Promise<{ return?: string }>;
}

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default async function TurnstilePage({ searchParams: searchParamsPromise }: TurnstilePageProps) {
  const lang = await getRequestLocale();
  const t = getTranslations(lang);
  const searchParams = await searchParamsPromise;
  const requestedReturn = sanitizeReturnPath(searchParams.return);
  const returnPath = requestedReturn === "/turnstile" ? "/login" : requestedReturn;
  const [config, branding] = await Promise.all([
    fetchTurnstileConfig().catch(() => null),
    fetchPublicBranding(),
  ]);

  return (
    <>
      <PublicHeader
        lang={lang}
        t={t}
        branding={{ name: branding.name, logoUrl: branding.logo_url }}
        showLogin={false}
      />
      <TurnstileChallengePage initialConfig={config} returnPath={returnPath} t={t.turnstile} />
    </>
  );
}
