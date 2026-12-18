"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AccessPerimeter } from "@/components/background/access-perimeter";
import { Modal } from "@/components/ui/modal";
import { TurnstileWidget } from "@/components/security/turnstile-widget";
import {
  getTurnstileChallenge,
  isTurnstileRequiredPayload,
  shouldSkipTelegramMiniAppChallenge,
  type TurnstileChallengeReason,
  type TurnstilePublicConfig,
} from "@/lib/turnstile";
import type { Translations } from "@/lib/i18n";
import { hasTelegramMiniAppInitData } from "@/lib/telegram-mini-app";
import { loadTelegramWebApp } from "@/lib/telegram-web-app-loader";

interface TurnstileProviderProps {
  initialConfig: TurnstilePublicConfig | null;
  t: Translations["turnstile"];
  children: React.ReactNode;
}

interface ChallengeJob {
  challenge: string;
  reason: TurnstileChallengeReason;
  resolve: (verified: boolean) => void;
}

function isSameOriginApiRequest(input: RequestInfo | URL): boolean {
  const url = new URL(input instanceof Request ? input.url : input.toString(), window.location.href);
  return url.origin === window.location.origin
    && url.pathname.startsWith("/api/")
    && !url.pathname.startsWith("/api/security/turnstile/");
}

async function readJson(response: Response): Promise<unknown> {
  return response.clone().json().catch(() => null);
}

export function TurnstileProvider({ initialConfig, t, children }: TurnstileProviderProps) {
  const nativeFetchRef = useRef<typeof window.fetch | null>(null);
  const configRef = useRef<TurnstilePublicConfig | null>(initialConfig);
  const queueRef = useRef<ChallengeJob[]>([]);
  const activeJobRef = useRef<ChallengeJob | null>(null);
  const pumpingRef = useRef(false);
  const verifyingRef = useRef(false);
  const [activeJob, setActiveJob] = useState<ChallengeJob | null>(null);
  const [widgetResetKey, setWidgetResetKey] = useState(0);
  const [verifying, setVerifying] = useState(false);
  const [verified, setVerified] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The Cloudflare script never loaded: no widget can ever appear, so the
  // modal would otherwise hold the suspended request forever with no way out.
  const [scriptUnavailable, setScriptUnavailable] = useState(false);

  const finishActiveJob = useCallback((verified: boolean) => {
    const job = activeJobRef.current;
    if (!job) return;
    activeJobRef.current = null;
    verifyingRef.current = false;
    setVerifying(false);
    setVerified(false);
    setError(null);
    setActiveJob(null);
    job.resolve(verified);
    setTimeout(() => {
      pumpingRef.current = false;
      pumpQueue();
    }, 0);
  }, []);

  const pumpQueue = useCallback(async () => {
    if (pumpingRef.current || activeJobRef.current || queueRef.current.length === 0) return;
    pumpingRef.current = true;
    const job = queueRef.current.shift()!;
    const config = configRef.current;
    if (!config?.enabled || !config.site_key) {
      pumpingRef.current = false;
      job.resolve(false);
      void pumpQueue();
      return;
    }
    activeJobRef.current = job;
    setActiveJob(job);
    setError(null);
    setScriptUnavailable(false);
    setWidgetResetKey((value) => value + 1);
  }, []);

  const enqueueChallenge = useCallback((challenge: string, reason: ChallengeJob["reason"]): Promise<boolean> => {
    return new Promise((resolve) => {
      queueRef.current.push({ challenge, reason, resolve });
      void pumpQueue();
    });
  }, [pumpQueue]);

  const refreshConfig = useCallback(async () => {
    const nativeFetch = nativeFetchRef.current;
    if (!nativeFetch) return configRef.current;
    try {
      const response = await nativeFetch("/api/security/turnstile/config", {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!response.ok) return configRef.current;
      const config = await response.json() as TurnstilePublicConfig;
      if (config && typeof config.enabled === "boolean") {
        configRef.current = config;
      }
    } catch {
      // Keep the server-provided configuration when the refresh is unavailable.
    }
    return configRef.current;
  }, []);

  useEffect(() => {
    nativeFetchRef.current = window.fetch.bind(window);
    void refreshConfig();
    const nativeFetch = nativeFetchRef.current;

    async function wrappedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
      if (!isSameOriginApiRequest(input)) return nativeFetch!(input, init);

      let firstRequest: Request;
      let retryRequest: Request;
      try {
        const request = new Request(input, init);
        firstRequest = request.clone();
        retryRequest = request.clone();
      } catch {
        return nativeFetch!(input, init);
      }

      const response = await nativeFetch!(firstRequest);
      if (response.status !== 429 && response.status !== 403) return response;
      const payload = await readJson(response);
      if (
        (response.status !== 429 && response.status !== 403)
        || !isTurnstileRequiredPayload(payload)
      ) return response;
      const challenge = getTurnstileChallenge(payload);
      if (!challenge) return response;
      const challengeReason: ChallengeJob["reason"] = response.status === 429 ? "rate_limit" : "security";
      if (
        shouldSkipTelegramMiniAppChallenge(challengeReason, configRef.current?.telegram_mini_app_enabled)
        && hasTelegramMiniAppInitData(await loadTelegramWebApp())
      ) {
        return response;
      }

      const challengeVerified = await enqueueChallenge(challenge, challengeReason);
      if (!challengeVerified) return response;
      return nativeFetch!(retryRequest);
    }

    window.fetch = wrappedFetch;
    return () => {
      if (window.fetch === wrappedFetch) window.fetch = nativeFetch!;
      nativeFetchRef.current = null;
    };
  }, [enqueueChallenge, refreshConfig]);

  async function handleToken(token: string) {
    const job = activeJobRef.current;
    const nativeFetch = nativeFetchRef.current;
    if (!job || !nativeFetch || verifyingRef.current) return;
    verifyingRef.current = true;
    setVerifying(true);
    try {
      const response = await nativeFetch("/api/security/turnstile/verify", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, challenge: job.challenge }),
      });
      const payload = await readJson(response) as { verified?: unknown } | null;
      if (!response.ok || payload?.verified !== true) throw new Error("verification_failed");
      verifyingRef.current = false;
      setVerifying(false);
      setError(null);
      setVerified(true);
      window.setTimeout(() => window.location.replace(window.location.href), 500);
    } catch {
      verifyingRef.current = false;
      setVerifying(false);
      setVerified(false);
      setError(t.error);
      setWidgetResetKey((value) => value + 1);
    }
  }

  function handleWidgetError(message?: string) {
    setVerified(false);
    const unavailable = message === "script_unavailable";
    setScriptUnavailable(unavailable);
    setError(unavailable ? t.unavailable : t.error);
    setWidgetResetKey((value) => value + 1);
  }

  function closeChallenge() {
    if (!verifying) finishActiveJob(false);
  }

  return (
    <>
      {children}
      {activeJob && configRef.current?.site_key && (
        <Modal
          onClose={closeChallenge}
          closeLabel={t.close}
          dismissible={scriptUnavailable}
          showCloseButton={scriptUnavailable}
          width="sm"
          panelClassName="overflow-hidden border-0"
          labelledBy="turnstile-heading"
        >
          <AccessPerimeter edge />
          <div className="relative z-10 space-y-4 p-2">
            <div>
              <h2 id="turnstile-heading" className="text-base font-semibold">{t.heading}</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                {activeJob.reason === "rate_limit" ? t.rate_limit_description : t.description}
              </p>
            </div>
            {verified ? (
              <div
                role="status"
                className="flex min-h-[65px] items-center justify-center rounded-lg border border-green-500/40 bg-green-500/10 px-4 text-sm font-medium text-green-500"
              >
                {t.success}
              </div>
            ) : (
              <TurnstileWidget
                key={`${activeJob.challenge}:${widgetResetKey}`}
                siteKey={configRef.current.site_key}
                resetKey={widgetResetKey}
                onToken={(token) => void handleToken(token)}
                onError={handleWidgetError}
              />
            )}
            {error && <p role="alert" className="text-xs text-accent-bright text-center">{error}</p>}
          </div>
        </Modal>
      )}
    </>
  );
}
