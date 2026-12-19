"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { parseRetryAfterSeconds } from "@/lib/response-status";
import {
  isTelegramLoginCodeActive,
  LOGIN_CODE_POLL_INTERVAL_MS,
  LOGIN_CODE_REQUEST_RETRY_MS,
  normalizeTelegramLoginCodeStatus,
  shouldRequestTelegramLoginCode,
  telegramLoginCodeFocusAction,
  telegramLoginCodePollDelayMs,
  telegramLoginCodeRefreshAction,
  telegramLoginCodeRefreshDelayMs,
  type TelegramLoginCodePhase,
  type TelegramLoginCodeStatus,
} from "@/lib/telegram-login-code";

const LOGIN_CODE_REQUEST_TIMEOUT_MS = 15_000;
const LOGIN_CODE_POLL_TIMEOUT_MS = 15_000;

export interface TelegramLoginCodeFlow {
  phase: TelegramLoginCodePhase;
  code: string | null;
  expiresAt: number | null;
  retryAt: number | null;
}

interface Options {
  next: string;
  enabled: boolean;
}

interface LoginCodeResponse {
  code?: unknown;
  poll_token?: unknown;
  expires_at?: unknown;
}

interface LoginCodeStatusResponse {
  status?: unknown;
}

export function useTelegramLoginCode({ next, enabled }: Options): TelegramLoginCodeFlow {
  const router = useRouter();
  const [phase, setPhase] = useState<TelegramLoginCodePhase>("idle");
  const [code, setCode] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [retryAt, setRetryAt] = useState<number | null>(null);

  const enabledRef = useRef(enabled);
  const phaseRef = useRef<TelegramLoginCodePhase>("idle");
  const codeRef = useRef<string | null>(null);
  const expiresAtRef = useRef<number | null>(null);
  const retryAtRef = useRef<number | null>(null);
  const pollTokenRef = useRef<string | null>(null);
  const generationRef = useRef(0);
  const requestControllerRef = useRef<AbortController | null>(null);
  const pollControllerRef = useRef<AbortController | null>(null);
  const pollInFlightRef = useRef(false);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autoRequestTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollStatusRef = useRef<(generation: number) => Promise<void>>(async () => {});
  const requestCodeRef = useRef<() => Promise<void>>(async () => {});

  enabledRef.current = enabled;

  const updatePhase = useCallback((nextPhase: TelegramLoginCodePhase) => {
    phaseRef.current = nextPhase;
    setPhase(nextPhase);
  }, []);

  const clearPollTimer = useCallback(() => {
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const clearRetryTimer = useCallback(() => {
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  }, []);

  const clearAutoRequestTimer = useCallback(() => {
    if (autoRequestTimerRef.current) {
      clearTimeout(autoRequestTimerRef.current);
      autoRequestTimerRef.current = null;
    }
  }, []);

  const applyRetryAfter = useCallback((seconds: number | null) => {
    clearRetryTimer();
    if (seconds === null) {
      retryAtRef.current = null;
      setRetryAt(null);
      return;
    }
    const until = Date.now() + seconds * 1000;
    retryAtRef.current = until;
    setRetryAt(until);
    retryTimerRef.current = setTimeout(() => {
      retryTimerRef.current = null;
      retryAtRef.current = null;
      setRetryAt(null);
    }, seconds * 1000);
  }, [clearRetryTimer]);

  const stopPolling = useCallback(() => {
    clearPollTimer();
    pollControllerRef.current?.abort();
    pollControllerRef.current = null;
    pollInFlightRef.current = false;
  }, [clearPollTimer]);

  const scheduleAutoRequest = useCallback((delayMs: number) => {
    clearAutoRequestTimer();
    const retryDelay = retryAtRef.current === null
      ? 0
      : Math.max(0, retryAtRef.current - Date.now());
    const delay = Math.max(0, delayMs, retryDelay);
    autoRequestTimerRef.current = setTimeout(() => {
      autoRequestTimerRef.current = null;
      if (!enabledRef.current) return;
      if (isTelegramLoginCodeActive(codeRef.current, expiresAtRef.current)) return;
      applyRetryAfter(null);
      void requestCodeRef.current();
    }, delay);
  }, [applyRetryAfter, clearAutoRequestTimer]);

  const schedulePoll = useCallback((delayMs: number, generation: number) => {
    clearPollTimer();
    if (generation !== generationRef.current) return;
    const boundedDelay = telegramLoginCodePollDelayMs({
      expiresAt: expiresAtRef.current,
      intervalMs: delayMs,
    });
    pollTimerRef.current = setTimeout(() => {
      pollTimerRef.current = null;
      void pollStatusRef.current(generation);
    }, boundedDelay);
  }, [clearPollTimer]);

  const refreshCode = useCallback((generation: number) => {
    if (generation !== generationRef.current) return;
    stopPolling();
    clearAutoRequestTimer();
    // Drop the server-invalidated or expired code before deciding whether a
    // replacement can be requested now. Keeping it in state would block the
    // active-code guard and leave a dead command on screen.
    codeRef.current = null;
    expiresAtRef.current = null;
    pollTokenRef.current = null;
    setCode(null);
    setExpiresAt(null);

    if (telegramLoginCodeRefreshAction({ retryAt: retryAtRef.current }) === "wait") {
      updatePhase("rate_limited");
      scheduleAutoRequest(0);
      return;
    }
    applyRetryAfter(null);
    void requestCodeRef.current();
  }, [
    applyRetryAfter,
    clearAutoRequestTimer,
    scheduleAutoRequest,
    stopPolling,
    updatePhase,
  ]);

  const scheduleExpiryRefresh = useCallback((generation: number) => {
    const delay = telegramLoginCodeRefreshDelayMs({ expiresAt: expiresAtRef.current });
    if (delay === null) return;
    clearAutoRequestTimer();

    function refreshWhenSettled() {
      autoRequestTimerRef.current = null;
      if (generation !== generationRef.current) return;
      if (!enabledRef.current) return;
      if (isTelegramLoginCodeActive(codeRef.current, expiresAtRef.current)) return;
      // The final status poll may still confirm a code used just before
      // expiry. Let it finish before rotating to a new one.
      if (pollInFlightRef.current) {
        autoRequestTimerRef.current = setTimeout(refreshWhenSettled, 250);
        return;
      }
      refreshCode(generation);
    }

    autoRequestTimerRef.current = setTimeout(refreshWhenSettled, delay);
  }, [clearAutoRequestTimer, refreshCode]);

  const pollStatus = useCallback(async (generation: number) => {
    const pollToken = pollTokenRef.current;
    if (!pollToken || generation !== generationRef.current) return;
    if (pollInFlightRef.current) return;

    const controller = new AbortController();
    pollControllerRef.current = controller;
    pollInFlightRef.current = true;
    const timeout = setTimeout(() => controller.abort(), LOGIN_CODE_POLL_TIMEOUT_MS);
    try {
      const response = await fetch("/api/auth/login-code/status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ poll_token: pollToken }),
        cache: "no-store",
        signal: controller.signal,
      });
      if (generation !== generationRef.current) return;

      if (response.status === 429) {
        const seconds = parseRetryAfterSeconds(response.headers.get("retry-after")) ?? 30;
        applyRetryAfter(seconds);
        schedulePoll(seconds * 1000, generation);
        return;
      }
      if (!response.ok) {
        if (expiresAtRef.current !== null && Date.now() >= expiresAtRef.current) {
          refreshCode(generation);
          return;
        }
        schedulePoll(LOGIN_CODE_POLL_INTERVAL_MS, generation);
        return;
      }

      const data = (await response.json()) as LoginCodeStatusResponse;
      if (generation !== generationRef.current) return;
      const status: TelegramLoginCodeStatus | null = normalizeTelegramLoginCodeStatus(data.status);
      if (status === "confirmed") {
        stopPolling();
        clearAutoRequestTimer();
        applyRetryAfter(null);
        updatePhase("confirmed");
        router.replace(next);
        return;
      }
      if (status === "expired" || status === "already_used") {
        refreshCode(generation);
        return;
      }
      if (status === null) {
        schedulePoll(LOGIN_CODE_POLL_INTERVAL_MS, generation);
        return;
      }

      applyRetryAfter(null);
      if (expiresAtRef.current !== null && Date.now() >= expiresAtRef.current) {
        refreshCode(generation);
        return;
      }
      schedulePoll(LOGIN_CODE_POLL_INTERVAL_MS, generation);
    } catch {
      if (generation !== generationRef.current) return;
      if (expiresAtRef.current !== null && Date.now() >= expiresAtRef.current) {
        refreshCode(generation);
        return;
      }
      schedulePoll(LOGIN_CODE_POLL_INTERVAL_MS, generation);
    } finally {
      clearTimeout(timeout);
      if (pollControllerRef.current === controller) {
        pollControllerRef.current = null;
        pollInFlightRef.current = false;
      }
    }
  }, [
    applyRetryAfter,
    clearAutoRequestTimer,
    next,
    refreshCode,
    router,
    scheduleAutoRequest,
    schedulePoll,
    stopPolling,
    updatePhase,
  ]);
  pollStatusRef.current = pollStatus;

  const requestCode = useCallback(async () => {
    if (!enabledRef.current) return;
    const now = Date.now();
    if (!shouldRequestTelegramLoginCode({
      enabled: enabledRef.current,
      hasActiveCode: isTelegramLoginCodeActive(codeRef.current, expiresAtRef.current, now),
      loading: phaseRef.current === "loading" || requestControllerRef.current !== null,
      retryAt: retryAtRef.current,
      now,
    })) {
      return;
    }

    const generation = generationRef.current + 1;
    generationRef.current = generation;
    requestControllerRef.current?.abort();
    stopPolling();
    clearAutoRequestTimer();
    clearRetryTimer();
    applyRetryAfter(null);
    pollTokenRef.current = null;
    codeRef.current = null;
    expiresAtRef.current = null;
    setCode(null);
    setExpiresAt(null);
    updatePhase("loading");

    const controller = new AbortController();
    requestControllerRef.current = controller;
    const timeout = setTimeout(() => controller.abort(), LOGIN_CODE_REQUEST_TIMEOUT_MS);
    try {
      const response = await fetch("/api/auth/login-code?terms_accepted=true", {
        method: "POST",
        cache: "no-store",
        signal: controller.signal,
      });
      if (generation !== generationRef.current) return;
      if (response.status === 429) {
        const seconds = parseRetryAfterSeconds(response.headers.get("retry-after")) ?? 30;
        applyRetryAfter(seconds);
        updatePhase("rate_limited");
        scheduleAutoRequest(seconds * 1000);
        return;
      }
      if (!response.ok) throw new Error("login code request failed");

      const data = (await response.json()) as LoginCodeResponse;
      if (generation !== generationRef.current) return;
      const nextCode = typeof data.code === "string" ? data.code.trim() : "";
      const pollToken = typeof data.poll_token === "string" ? data.poll_token : "";
      const nextExpiry = typeof data.expires_at === "string" ? Date.parse(data.expires_at) : Number.NaN;
      if (!nextCode || !pollToken || !Number.isFinite(nextExpiry)) {
        throw new Error("invalid login code response");
      }

      codeRef.current = nextCode;
      expiresAtRef.current = nextExpiry;
      pollTokenRef.current = pollToken;
      setCode(nextCode);
      setExpiresAt(nextExpiry);
      updatePhase("ready");
      applyRetryAfter(null);
      schedulePoll(LOGIN_CODE_POLL_INTERVAL_MS, generation);
      scheduleExpiryRefresh(generation);
    } catch {
      if (generation === generationRef.current) {
        updatePhase("error");
        scheduleAutoRequest(LOGIN_CODE_REQUEST_RETRY_MS);
      }
    } finally {
      clearTimeout(timeout);
      if (requestControllerRef.current === controller) {
        requestControllerRef.current = null;
      }
    }
  }, [
    applyRetryAfter,
    clearAutoRequestTimer,
    clearRetryTimer,
    scheduleAutoRequest,
    scheduleExpiryRefresh,
    schedulePoll,
    stopPolling,
    updatePhase,
  ]);
  requestCodeRef.current = requestCode;

  useEffect(() => {
    if (!enabled) {
      generationRef.current += 1;
      requestControllerRef.current?.abort();
      stopPolling();
      clearAutoRequestTimer();
      clearRetryTimer();
      applyRetryAfter(null);
      return;
    }

    if (isTelegramLoginCodeActive(codeRef.current, expiresAtRef.current)) return;
    if (phaseRef.current === "loading" || requestControllerRef.current !== null) return;
    if (retryAtRef.current !== null && retryAtRef.current > Date.now()) return;

    // Deferred so Strict Mode's mount/unmount/mount cycle issues exactly one
    // code request instead of creating a second code for the same screen.
    const timer = setTimeout(() => {
      if (!enabledRef.current) return;
      if (isTelegramLoginCodeActive(codeRef.current, expiresAtRef.current)) return;
      if (phaseRef.current === "loading" || requestControllerRef.current !== null) return;
      if (retryAtRef.current !== null && retryAtRef.current > Date.now()) return;
      void requestCodeRef.current();
    }, 0);

    return () => clearTimeout(timer);
  }, [applyRetryAfter, clearAutoRequestTimer, clearRetryTimer, enabled, stopPolling]);

  useEffect(() => {
    function pollWhenActive() {
      const action = telegramLoginCodeFocusAction({
        visible: document.visibilityState === "visible",
        hasPollToken: pollTokenRef.current !== null,
        phase: phaseRef.current,
        expiresAt: expiresAtRef.current,
        retryAt: retryAtRef.current,
      });
      if (action === "expire") {
        // Make one final status check before rotating. A confirmation sent
        // just before expiry must still be able to establish the session; if
        // another poll is already in flight this call is a no-op and that
        // response decides the outcome.
        void pollStatusRef.current(generationRef.current);
        return;
      }
      if (action === "poll") {
        void pollStatusRef.current(generationRef.current);
      }
    }

    document.addEventListener("visibilitychange", pollWhenActive);
    window.addEventListener("focus", pollWhenActive);
    return () => {
      document.removeEventListener("visibilitychange", pollWhenActive);
      window.removeEventListener("focus", pollWhenActive);
    };
  }, []);

  useEffect(() => () => {
    generationRef.current += 1;
    requestControllerRef.current?.abort();
    stopPolling();
    clearAutoRequestTimer();
    clearRetryTimer();
  }, [clearAutoRequestTimer, clearRetryTimer, stopPolling]);

  return { phase, code, expiresAt, retryAt };
}
