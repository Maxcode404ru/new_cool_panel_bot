"use client";

import { useEffect, useState } from "react";
import { AccessPerimeter } from "@/components/background/access-perimeter";
import { Button } from "@/components/ui/button";
import { TurnstileWidget } from "@/components/security/turnstile-widget";
import type { Translations } from "@/lib/i18n";
import type { TurnstilePublicConfig } from "@/lib/turnstile";
import { hasTelegramMiniAppInitData } from "@/lib/telegram-mini-app";
import { loadTelegramWebApp } from "@/lib/telegram-web-app-loader";

interface TurnstileChallengePageProps {
  initialConfig: TurnstilePublicConfig | null;
  returnPath: string;
  t: Translations["turnstile"];
}

export function TurnstileChallengePage({ initialConfig, returnPath, t }: TurnstileChallengePageProps) {
  const [config, setConfig] = useState<TurnstilePublicConfig | null>(initialConfig);
  const [challenge, setChallenge] = useState<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const [verifying, setVerifying] = useState(false);
  const [verified, setVerified] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadConfig() {
    try {
      const response = await fetch("/api/security/turnstile/config", { cache: "no-store" });
      if (!response.ok) throw new Error("config_failed");
      setConfig(await response.json() as TurnstilePublicConfig);
    } catch {
      setError(t.unavailable);
    }
  }

  async function issueChallenge() {
    setError(null);
    setChallenge(null);
    try {
      const response = await fetch("/api/security/turnstile/challenge", { method: "POST" });
      const body = await response.json().catch(() => null) as { required?: boolean; challenge?: string | null } | null;
      if (!response.ok || body?.required !== true || typeof body.challenge !== "string") {
        throw new Error("challenge_failed");
      }
      setChallenge(body.challenge);
      setResetKey((value) => value + 1);
    } catch {
      setError(t.unavailable);
    }
  }

  useEffect(() => {
    if (!config) {
      void loadConfig();
      return;
    }
    let cancelled = false;
    void loadTelegramWebApp().then((webApp) => {
      if (cancelled) return;
      if (hasTelegramMiniAppInitData(webApp) && config.telegram_mini_app_enabled !== true) {
        window.location.replace(returnPath);
        return;
      }
      if (config.enabled && config.site_key) void issueChallenge();
      else setError(t.unavailable);
    });
    return () => {
      cancelled = true;
    };
    // The challenge is intentionally issued once when the page is opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config?.enabled, config?.site_key, config?.telegram_mini_app_enabled, returnPath]);

  async function handleToken(token: string) {
    if (!challenge || verifying) return;
    setVerifying(true);
    setError(null);
    try {
      const response = await fetch("/api/security/turnstile/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, challenge }),
      });
      const body = await response.json().catch(() => null) as { verified?: unknown } | null;
      if (!response.ok || body?.verified !== true) throw new Error("verification_failed");
      setVerifying(false);
      setVerified(true);
      window.setTimeout(() => window.location.replace(returnPath), 500);
    } catch {
      setVerifying(false);
      setVerified(false);
      setError(t.error);
      setResetKey((value) => value + 1);
    }
  }

  function handleWidgetError(message?: string) {
    setVerifying(false);
    setVerified(false);
    setError(message === "script_unavailable" ? t.unavailable : t.error);
    setResetKey((value) => value + 1);
  }

  return (
    <main className="flex min-h-[calc(100vh-56px)] items-center justify-center px-4 py-16">
      <section className="relative w-full max-w-md overflow-hidden rounded-xl border-0 bg-background/80 p-6 text-center shadow-2xl backdrop-blur-md">
        <AccessPerimeter edge />
        <div className="relative z-10">
          <h1 className="text-xl font-semibold">{t.heading}</h1>
          <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{t.description}</p>
          <div className="mt-6 min-h-[65px]">
            {verified ? (
              <div
                role="status"
                className="flex min-h-[65px] items-center justify-center rounded-lg border border-green-500/40 bg-green-500/10 px-4 text-sm font-medium text-green-500"
              >
                {t.success}
              </div>
            ) : challenge && config?.site_key ? (
              <TurnstileWidget
                key={`${challenge}:${resetKey}`}
                siteKey={config.site_key}
                resetKey={resetKey}
                onToken={(token) => void handleToken(token)}
                onError={handleWidgetError}
              />
            ) : null}
            {!challenge && !error && <p className="text-xs text-muted-foreground">{t.loading}</p>}
          </div>
          {error && <p role="alert" className="mt-4 text-xs text-accent-bright">{error}</p>}
          {error && (
            <Button type="button" variant="secondary" size="sm" className="mt-4" onClick={() => void issueChallenge()}>
              {t.retry}
            </Button>
          )}
        </div>
      </section>
    </main>
  );
}
