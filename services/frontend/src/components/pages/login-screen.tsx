"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getTranslations } from "@/lib/i18n";
import type { Locale, Translations } from "@/lib/i18n";
import { TelegramLoginCodePanel } from "@/components/cabinet/telegram-login-code-panel";
import { TelegramLoginButton } from "@/components/cabinet/telegram-login-button";
import { ExternalLoginButtons } from "@/components/cabinet/external-login-buttons";
import { TelegramWebAppGate } from "@/components/cabinet/telegram-webapp-gate";
import { useTelegramLoginCode } from "@/hooks/use-telegram-login-code";
import { useTelegramLoginSurface } from "@/hooks/use-telegram-login-surface";
import { formatDateTime } from "@/lib/format";
import { sanitizeNextPath } from "@/lib/navigation";
import { isTelegramMiniAppLaunch } from "@/lib/telegram-web-app-loader";
import {
  publicTelegramLoginBotUsername,
  resolveTelegramProviderAvailability,
  shouldEnableTelegramLoginCode,
} from "@/lib/telegram-login";
import type { ProviderStatus } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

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
  errorParam?: string;
  next?: string;
  providers?: ProviderStatus[] | null;
  banReason?: string;
  banUntil?: string;
}

function TermsNotice({ t }: { t: Translations["login"] }) {
  return (
    <p className="mx-auto mt-6 max-w-[20rem] border-t border-border/60 pt-5 text-balance text-center text-xs leading-relaxed text-muted-foreground">
      {t.terms_notice_prefix}{" "}
      <Link href="/terms" className="text-accent-bright hover:opacity-80 underline">
        {t.terms_notice_terms_link}
      </Link>{" "}
      {t.terms_notice_and}{" "}
      <Link href="/privacy" className="text-accent-bright hover:opacity-80 underline">
        {t.terms_notice_privacy_link}
      </Link>{" "}
      {t.terms_notice_suffix}
    </p>
  );
}

export function LoginScreen({ lang, errorParam, next: nextParam, providers = null, banReason, banUntil }: LoginScreenProps) {
  const translations = getTranslations(lang);
  const t = translations.login;

  const errorCode = errorParam && errorParam in ERROR_KEYS
    ? (errorParam as keyof typeof ERROR_KEYS)
    : null;
  const errorKey = errorCode ? ERROR_KEYS[errorCode] : null;
  const next = sanitizeNextPath(nextParam);
  const showBanDetails = errorCode === "banned" && (banReason || banUntil);
  const [isMiniApp, setIsMiniApp] = useState<boolean | null>(null);
  const telegramAvailable = resolveTelegramProviderAvailability(providers);
  const botUsername = publicTelegramLoginBotUsername();
  const telegramSurface = useTelegramLoginSurface(telegramAvailable);
  const showOAuth = telegramSurface.surface === "oauth";
  const showCode = telegramSurface.surface === "code";
  const loginCode = useTelegramLoginCode({
    next,
    enabled: shouldEnableTelegramLoginCode({
      miniAppResolved: isMiniApp !== null,
      miniApp: isMiniApp === true,
      surface: telegramSurface.surface,
      hasBotUsername: botUsername !== null,
    }),
  });

  useEffect(() => {
    setIsMiniApp(isTelegramMiniAppLaunch());
  }, []);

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

            {isMiniApp === null ? (
              <div
                aria-hidden="true"
                className="h-[74px] rounded-xl border border-border bg-background/40 animate-pulse motion-reduce:animate-none"
              />
            ) : isMiniApp === true ? (
              <div className="space-y-4">
                <p className="text-sm text-muted-foreground text-center leading-relaxed">
                  {t.miniapp_auth_failed}
                </p>
                <Button
                  type="button"
                  variant="primary"
                  size="lg"
                  onClick={() => window.location.reload()}
                  className="w-full"
                >
                  {t.miniapp_retry}
                </Button>
              </div>
            ) : (
              <>
                {showOAuth && (
                  <TelegramLoginButton t={t} checking={telegramSurface.checking} next={next} />
                )}

                {showCode && botUsername !== null && (
                  <TelegramLoginCodePanel
                    flow={loginCode}
                    t={t}
                    username={botUsername}
                    unreachable={telegramAvailable === true}
                  />
                )}

                {showCode && botUsername === null && (
                  <p className="rounded-lg border border-border bg-background/40 px-4 py-3 text-center text-xs leading-relaxed text-muted-foreground">
                    {t.code_login_config_missing}
                  </p>
                )}

                <ExternalLoginButtons providers={providers ?? []} t={t} next={next} />
              </>
            )}

            <TermsNotice t={t} />
          </Card>
        </div>
      </main>
    </TelegramWebAppGate>
  );
}
