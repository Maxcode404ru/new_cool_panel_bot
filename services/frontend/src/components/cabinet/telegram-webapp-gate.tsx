"use client";

import { useEffect, useState } from "react";
import { BootScreen, type BootStage } from "@/components/pages/boot-screen";
import type { Translations } from "@/lib/i18n";
import { readTelegramMiniAppIdentity } from "@/lib/telegram-mini-app";
import {
  isTelegramMiniAppLaunch,
  loadTelegramWebApp,
  readTelegramMiniAppLaunchInitData,
} from "@/lib/telegram-web-app-loader";

interface TelegramWebAppGateProps {
  next: string;
  t: Translations["boot"];
  children: React.ReactNode;
}

const WEB_APP_AUTH_TIMEOUT_MS = 5_000;
const WEB_APP_FALLBACK_TIMEOUT_MS = 15_000;
const WEB_APP_NAVIGATION_DELAY_MS = 100;

export function TelegramWebAppGate({ next, t, children }: TelegramWebAppGateProps) {
  const [ready, setReady] = useState(true);
  const [stage, setStage] = useState<BootStage>("interface");

  useEffect(() => {
    if (!isTelegramMiniAppLaunch()) {
      setReady(true);
      return;
    }

    // A Mini App launch means the user already started the bot and accepted the
    // service rules, so auto-auth starts immediately.
    setReady(false);
    let cancelled = false;
    const controller = new AbortController();
    let authTimer: number | undefined;
    const fallbackTimer = window.setTimeout(() => {
      if (!cancelled) setReady(true);
    }, WEB_APP_FALLBACK_TIMEOUT_MS);
    const showLogin = () => {
      if (cancelled) return;
      window.clearTimeout(fallbackTimer);
      setReady(true);
    };

    async function authenticate() {
      setStage("telegram");
      const launchInitData = readTelegramMiniAppLaunchInitData();
      // Skip the telegram.org script request when Telegram already left the
      // signed launch data in the URL or in its session storage.
      const webApp = window.Telegram?.WebApp ?? (launchInitData ? null : await loadTelegramWebApp());
      if (cancelled) return;
      const { initData } = readTelegramMiniAppIdentity(webApp, launchInitData);
      if (!initData.trim()) {
        showLogin();
        return;
      }

      try {
        webApp?.ready();
      } catch {
        showLogin();
        return;
      }

      setStage("auth");
      authTimer = window.setTimeout(() => controller.abort(), WEB_APP_AUTH_TIMEOUT_MS);
      const response = await fetch("/api/auth/telegram/webapp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ init_data: initData, terms_accepted: true }),
        signal: controller.signal,
      });
      window.clearTimeout(authTimer);
      if (!response.ok) throw new Error("webapp auth failed");
      if (cancelled) return;
      setStage("redirect");
      await new Promise((resolve) => window.setTimeout(resolve, WEB_APP_NAVIGATION_DELAY_MS));
      if (!cancelled) window.location.replace(next);
    }

    authenticate().catch(showLogin);

    return () => {
      cancelled = true;
      window.clearTimeout(fallbackTimer);
      window.clearTimeout(authTimer);
      controller.abort();
    };
  }, [next]);

  if (!ready) return <BootScreen stage={stage} t={t} />;
  return <>{children}</>;
}
