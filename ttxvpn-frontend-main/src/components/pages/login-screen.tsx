import Link from "next/link";
import { getTranslations } from "@/lib/i18n";
import type { Locale } from "@/lib/i18n";
import { TelegramLoginGate } from "@/components/cabinet/telegram-login-gate";
import { ExternalLoginButtons } from "@/components/cabinet/external-login-buttons";
import { TelegramWebAppGate } from "@/components/cabinet/telegram-webapp-gate";
import { formatDateTime } from "@/lib/format";
import { sanitizeNextPath } from "@/lib/navigation";
import type { ProviderStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";

const ERROR_KEYS = {
  denied: "error_denied",
  expired: "error_expired",
  banned: "error_banned",
  no_username: "error_no_username",
  unknown_user: "error_unknown_user",
  external_failed: "error_external_failed",
  external_support_required: "error_external_support_required",
  generic: "error_generic",
} as const;

interface LoginScreenProps {
  lang: Locale;
  telegramCodeOnly?: boolean;
  errorParam?: string;
  next?: string;
  providers?: ProviderStatus[];
  banReason?: string;
  banUntil?: string;
}

export function LoginScreen({ lang, errorParam, next: nextParam, providers = [], banReason, banUntil, telegramCodeOnly }: LoginScreenProps) {
  const translations = getTranslations(lang);
  const t = translations.login;

  const errorCode = errorParam && errorParam in ERROR_KEYS
    ? (errorParam as keyof typeof ERROR_KEYS)
    : null;
  const errorKey = errorCode ? ERROR_KEYS[errorCode] : null;
  const next = sanitizeNextPath(nextParam);
  const showBanDetails = errorCode === "banned" && (banReason || banUntil);

  return (
    <TelegramWebAppGate next={next} t={translations.boot}>
      <main className="relative min-h-screen flex items-center justify-center px-6 pb-8 pt-20 overflow-hidden">
        <div
          aria-hidden
          className="glow-accent pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[700px] h-[400px] opacity-[0.08] blur-[150px]"
        />

        <div className="relative z-10 w-full max-w-sm">
          <Card padding="xl">
            <h1 className="text-xl font-bold tracking-tight text-center mb-2">{t.heading}</h1>
            <p className="text-sm text-muted-foreground text-center mb-7 leading-relaxed">
              {t.subtitle}
            </p>

            {errorKey && (
              <div className="mb-5 rounded-lg border border-accent/30 bg-accent/10 px-4 py-3 text-sm text-accent-bright text-center">
                <p>{t[errorKey as keyof typeof t]}</p>
                {showBanDetails && (
                  <div className="mt-2 pt-2 border-t border-accent/20 text-xs text-muted-foreground space-y-0.5">
                    {banReason && (
                      <p>
                        {t.ban_reason_prefix} {banReason}
                      </p>
                    )}
                    {banUntil && (
                      <p>
                        {t.ban_until_prefix} {formatDateTime(banUntil, lang)}
                      </p>
                    )}
                  </div>
                )}
              </div>
            )}

            <TelegramLoginGate t={t} next={next} codeOnly={telegramCodeOnly} />
            <ExternalLoginButtons providers={providers} t={t} />

            <p className="mt-6 text-xs text-muted-foreground text-center leading-relaxed">
              {t.terms_notice_prefix}{" "}
              <Link href="/information?tab=documents&document=terms" className="text-accent-bright hover:opacity-80 underline">
                {t.terms_notice_terms_link}
              </Link>{" "}
              {t.terms_notice_and}{" "}
              <Link href="/information?tab=documents&document=privacy" className="text-accent-bright hover:opacity-80 underline">
                {t.terms_notice_privacy_link}
              </Link>{" "}
              {t.terms_notice_suffix}
            </p>
          </Card>
        </div>
      </main>
    </TelegramWebAppGate>
  );
}
