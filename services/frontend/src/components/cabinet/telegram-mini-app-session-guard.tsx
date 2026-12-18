"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { BootScreen, type BootStage } from "@/components/pages/boot-screen";
import type { Translations } from "@/lib/i18n";
import {
  matchesTelegramSession,
  readTelegramMiniAppIdentity,
} from "@/lib/telegram-mini-app";
import { isTelegramMiniAppLaunch, loadTelegramWebApp, readTelegramMiniAppLaunchInitData } from "@/lib/telegram-web-app-loader";

interface TelegramMiniAppSessionGuardProps {
  sessionTelegramId: number | null;
  t: Translations["boot"];
  loading?: React.ReactNode;
  children: React.ReactNode;
}

type GuardState = "checking" | "ready";

const WEB_APP_AUTH_TIMEOUT_MS = 5_000;
const WEB_APP_NAVIGATION_DELAY_MS = 250;
const SESSION_REFRESH_PARAM = "__twentur_tg_session_refresh";

const TelegramMiniAppContext = createContext(false);

export function useTelegramMiniApp(): boolean {
  return useContext(TelegramMiniAppContext);
}

function clearStaleSession() {
  window.location.replace("/api/auth/clear-session");
}

export function TelegramMiniAppSessionGuard({ sessionTelegramId, t, loading, children }: TelegramMiniAppSessionGuardProps) {
  const [state, setState] = useState<GuardState>("checking");
  const [stage, setStage] = useState<BootStage>("interface");
  const [isMiniApp, setIsMiniApp] = useState(false);

  useEffect(() => {
    if (!isTelegramMiniAppLaunch()) {
      setState("ready");
      return;
    }

    let cancelled = false;
    const controller = new AbortController();
    let authTimer: number | undefined;

    async function verifySession() {
      setStage("telegram");
      const launchInitData = readTelegramMiniAppLaunchInitData();
      // Skip the telegram.org script request when Telegram already left the
      // signed launch data in the URL or in its session storage.
      const webApp = window.Telegram?.WebApp ?? (launchInitData ? null : await loadTelegramWebApp());
      if (cancelled) return;
      const identity = readTelegramMiniAppIdentity(webApp, launchInitData);

      if (!identity.initData.trim()) {
        setState("ready");
        return;
      }

      setIsMiniApp(true);

      const currentUrl = new URL(window.location.href);
      if (currentUrl.searchParams.get(SESSION_REFRESH_PARAM) === "1") {
        if (matchesTelegramSession(sessionTelegramId, identity.userId)) {
          currentUrl.searchParams.delete(SESSION_REFRESH_PARAM);
          window.history.replaceState(null, "", currentUrl.href);
          setState("ready");
        } else {
          clearStaleSession();
        }
        return;
      }

      if (matchesTelegramSession(sessionTelegramId, identity.userId)) {
        setState("ready");
        return;
      }

      try {
        webApp?.ready();
      } catch {
        // A partially initialized Telegram bridge does not invalidate initData;
        // continue with the signed exchange and let the backend decide.
      }

      setStage("session");
      authTimer = window.setTimeout(() => controller.abort(), WEB_APP_AUTH_TIMEOUT_MS);
      const response = await fetch("/api/auth/telegram/webapp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ init_data: identity.initData, terms_accepted: true }),
        signal: controller.signal,
      });
      window.clearTimeout(authTimer);
      if (!response.ok) throw new Error("webapp auth failed");
      if (cancelled) return;
      setStage("redirect");
      await new Promise<void>((resolve) => window.setTimeout(resolve, WEB_APP_NAVIGATION_DELAY_MS));
      if (cancelled) return;
      currentUrl.searchParams.set(SESSION_REFRESH_PARAM, "1");
      window.location.replace(currentUrl.href);
    }

    verifySession().catch(() => {
      if (!cancelled) clearStaleSession();
    });

    return () => {
      cancelled = true;
      window.clearTimeout(authTimer);
      controller.abort();
    };
  }, [sessionTelegramId]);

  if (state !== "ready") return loading ?? <BootScreen stage={stage} t={t} />;

  return (
    <TelegramMiniAppContext.Provider value={isMiniApp}>
      {children}
    </TelegramMiniAppContext.Provider>
  );
}
