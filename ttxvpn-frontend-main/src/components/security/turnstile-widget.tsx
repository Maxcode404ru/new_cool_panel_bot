"use client";

import { useEffect, useRef } from "react";
import { TURNSTILE_SCRIPT_URL } from "@/lib/turnstile";
import { loadTurnstileScript } from "@/lib/turnstile-script-loader";

interface TurnstileRenderOptions {
  sitekey: string;
  action: string;
  theme: "dark" | "light" | "auto";
  size: "normal" | "flexible" | "compact";
  callback: (token: string) => void;
  "error-callback": (error?: unknown) => boolean;
  "expired-callback": () => void;
  "timeout-callback": () => void;
}

interface TurnstileApi {
  ready(callback: () => void): void;
  render(container: HTMLElement, options: TurnstileRenderOptions): string;
  reset(widgetId: string): void;
  remove(widgetId: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
    __twenturTurnstileReady?: boolean;
  }
}

interface TurnstileWidgetProps {
  siteKey: string;
  resetKey: number;
  onToken: (token: string) => void;
  onError: (message?: string) => void;
}

function errorMessage(error: unknown): string | undefined {
  return typeof error === "string" && error ? error : undefined;
}

export function TurnstileWidget({ siteKey, resetKey, onToken, onError }: TurnstileWidgetProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const onTokenRef = useRef(onToken);
  const onErrorRef = useRef(onError);
  onTokenRef.current = onToken;
  onErrorRef.current = onError;

  useEffect(() => {
    let cancelled = false;
    let widgetId: string | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;

    function renderWidget(api: TurnstileApi) {
      const container = containerRef.current;
      if (cancelled || !container) return;
      try {
        widgetId = api.render(container, {
          sitekey: siteKey,
          action: "ttxvpn",
          theme: "dark",
          size: "flexible",
          callback: (token) => onTokenRef.current(token),
          "error-callback": (error) => {
            onErrorRef.current(errorMessage(error));
            return true;
          },
          "expired-callback": () => onErrorRef.current(),
          "timeout-callback": () => onErrorRef.current(),
        });
      } catch (error) {
        onErrorRef.current(errorMessage(error));
      }
    }

    function waitForApi() {
      if (window.__twenturTurnstileReady && window.turnstile) {
        if (pollTimer) clearInterval(pollTimer);
        pollTimer = null;
        renderWidget(window.turnstile);
      }
    }

    const onScriptReady = () => waitForApi();
    window.addEventListener("twentur-turnstile-ready", onScriptReady);
    waitForApi();
    if (!window.__twenturTurnstileReady) {
      // The script is not part of the root layout: a mounted widget is the
      // only trigger that needs it, and the caller already renders a
      // bounded waiting state for the challenge.
      void loadTurnstileScript();
      pollTimer = setInterval(waitForApi, 100);
      setTimeout(() => {
        if (!cancelled && !window.__twenturTurnstileReady) onErrorRef.current("script_unavailable");
      }, 10000);
    }

    return () => {
      cancelled = true;
      if (pollTimer) clearInterval(pollTimer);
      window.removeEventListener("twentur-turnstile-ready", onScriptReady);
      if (widgetId && window.turnstile) window.turnstile.remove(widgetId);
    };
  }, [siteKey, resetKey]);

  return <div ref={containerRef} className="flex min-h-[65px] w-full justify-center" data-turnstile-script={TURNSTILE_SCRIPT_URL} />;
}
