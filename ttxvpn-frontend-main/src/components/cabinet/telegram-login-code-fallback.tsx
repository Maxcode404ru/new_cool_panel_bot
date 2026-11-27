"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Translations } from "@/lib/i18n";
import {
  DEFAULT_RETRY_AFTER_SECONDS,
  isRateLimitedResponse,
  parseRetryAfterSeconds,
} from "@/lib/response-status";

const BOT_USERNAME = process.env.NEXT_PUBLIC_BOT_USERNAME;
const POLL_INTERVAL_MS = 5000;

interface TelegramLoginCodeFallbackProps {
  t: Translations["login"];
  next: string;
}

type Phase = "loading" | "ready" | "expired" | "error" | "rate_limited";

function formatMMSS(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds);
  const minutes = Math.floor(clamped / 60);
  const seconds = clamped % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function retryDelaySeconds(response: Response): number {
  return parseRetryAfterSeconds(response.headers.get("retry-after")) ?? DEFAULT_RETRY_AFTER_SECONDS;
}

export function TelegramLoginCodeFallback({ t, next }: TelegramLoginCodeFallbackProps) {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("loading");
  const [code, setCode] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(null);
  const [retrySeconds, setRetrySeconds] = useState<number | null>(null);
  const pollTokenRef = useRef<string | null>(null);
  const expiresAtRef = useRef<number | null>(null);
  const retryAtRef = useRef<number | null>(null);
  const pollGenerationRef = useRef(0);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const tickTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  function stopPolling() {
    pollGenerationRef.current += 1;
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (tickTimerRef.current) {
      clearInterval(tickTimerRef.current);
      tickTimerRef.current = null;
    }
  }

  function setRetryAfter(seconds: number | null) {
    retryAtRef.current = seconds === null ? null : Date.now() + seconds * 1000;
    setRetrySeconds(seconds);
  }

  function startTicking() {
    if (tickTimerRef.current) clearInterval(tickTimerRef.current);
    const tick = () => {
      const now = Date.now();
      if (expiresAtRef.current) {
        setRemainingSeconds(Math.max(0, Math.round((expiresAtRef.current - now) / 1000)));
      }
      if (retryAtRef.current) {
        const seconds = Math.max(0, Math.ceil((retryAtRef.current - now) / 1000));
        if (seconds === 0) retryAtRef.current = null;
        setRetrySeconds(seconds > 0 ? seconds : null);
      }
    };
    tick();
    tickTimerRef.current = setInterval(tick, 1000);
  }

  function schedulePoll(delayMs: number, generation: number) {
    if (generation !== pollGenerationRef.current) return;
    const expiresAt = expiresAtRef.current;
    const untilExpiryMs = expiresAt ? Math.max(0, expiresAt - Date.now()) : delayMs;
    pollTimerRef.current = setTimeout(() => void pollStatus(generation), Math.min(delayMs, untilExpiryMs));
  }

  async function pollStatus(generation: number) {
    const pollToken = pollTokenRef.current;
    if (!pollToken || generation !== pollGenerationRef.current) return;
    if (expiresAtRef.current && Date.now() >= expiresAtRef.current) {
      stopPolling();
      setRetryAfter(null);
      setPhase("expired");
      return;
    }
    try {
      const res = await fetch("/api/auth/login-code/status", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ poll_token: pollToken }),
      });
      if (generation !== pollGenerationRef.current) return;
      if (isRateLimitedResponse(res)) {
        const seconds = retryDelaySeconds(res);
        setRetryAfter(seconds);
        schedulePoll(seconds * 1000, generation);
        return;
      }
      setRetryAfter(null);
      if (!res.ok) {
        schedulePoll(POLL_INTERVAL_MS, generation);
        return;
      }
      const data: { status: "pending" | "expired" | "confirmed" } = await res.json();
      if (generation !== pollGenerationRef.current) return;
      if (data.status === "confirmed") {
        stopPolling();
        router.replace(next);
      } else if (data.status === "expired") {
        stopPolling();
        setPhase("expired");
      } else {
        schedulePoll(POLL_INTERVAL_MS, generation);
      }
    } catch {
      schedulePoll(POLL_INTERVAL_MS, generation);
    }
  }

  function startPolling() {
    stopPolling();
    schedulePoll(POLL_INTERVAL_MS, pollGenerationRef.current);
  }

  async function requestCode() {
    stopPolling();
    const generation = pollGenerationRef.current;
    pollTokenRef.current = null;
    expiresAtRef.current = null;
    setCode(null);
    setRetryAfter(null);
    setPhase("loading");
    try {
      const res = await fetch("/api/auth/login-code", { method: "POST" });
      if (generation !== pollGenerationRef.current) return;
      if (isRateLimitedResponse(res)) {
        setRetryAfter(retryDelaySeconds(res));
        setPhase("rate_limited");
        startTicking();
        return;
      }
      if (!res.ok) throw new Error("init failed");
      const data: { code: string; poll_token: string; expires_at: string } = await res.json();
      if (generation !== pollGenerationRef.current) return;
      pollTokenRef.current = data.poll_token;
      expiresAtRef.current = new Date(data.expires_at).getTime();
      setCode(data.code);
      setPhase("ready");
      startPolling();
      startTicking();
    } catch {
      if (generation === pollGenerationRef.current) setPhase("error");
    }
  }

  useEffect(() => {
    requestCode();
    return stopPolling;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleCopy() {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(`/login ${code}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API unavailable/denied — the code is still visible to
      // select and copy manually.
    }
  }

  return (
    <div className="w-full">
      <p className="text-xs text-muted-foreground text-center mb-4 leading-relaxed">{t.code_fallback_hint}</p>

      {phase === "loading" && (
        <div className="flex items-center justify-center py-5">
          <RotateCw size={18} className="motion-safe:animate-spin text-muted-foreground" />
        </div>
      )}

      {(phase === "ready" || phase === "expired") && code && (
        <div className="space-y-3">
          <div
            className={cn(
              "flex items-center gap-2 rounded-md border pl-3 pr-1.5 py-1.5",
              phase === "expired" ? "border-border text-muted-foreground/50" : "border-border bg-background/60"
            )}
          >
            <code className="flex-1 min-w-0 truncate font-mono text-sm tracking-wide">/login {code}</code>
            <button
              type="button"
              onClick={handleCopy}
              disabled={phase === "expired"}
              aria-label={t.code_fallback_copy_label}
              className="shrink-0 rounded-md border border-border px-2 py-1.5 text-[11px] text-muted-foreground transition-colors hover:text-foreground disabled:opacity-50 disabled:hover:text-muted-foreground"
            >
              {copied ? t.code_fallback_copied_label : t.code_fallback_copy_label}
            </button>
          </div>

          {phase === "expired" ? (
            <p className="text-xs text-accent-bright text-center">{t.code_expired}</p>
          ) : (
            <>
              <p className="text-xs text-muted-foreground text-center">
                {t.code_fallback_instructions_prefix}
                {BOT_USERNAME ? ` @${BOT_USERNAME}` : ""}
              </p>
              {remainingSeconds !== null && (
                <p className="text-[11px] text-muted-foreground/70 text-center">
                  {t.code_fallback_expires_in_prefix} {formatMMSS(remainingSeconds)}
                </p>
              )}
              {retrySeconds !== null && (
                <p role="status" className="text-[11px] text-accent-bright text-center">
                  {t.code_status_rate_limited.replace("{time}", formatMMSS(retrySeconds))}
                </p>
              )}
            </>
          )}
        </div>
      )}

      {phase === "error" && <p className="text-xs text-accent-bright text-center py-2">{t.code_fallback_error}</p>}

      {phase === "rate_limited" && (
        <p role="status" className="text-xs text-accent-bright text-center py-2">
          {retrySeconds !== null
            ? t.code_fallback_rate_limited.replace("{time}", formatMMSS(retrySeconds))
            : t.code_fallback_error}
        </p>
      )}

      {(phase === "expired" || phase === "error" || phase === "rate_limited") && (
        <Button
          type="button"
          variant="secondary"
          size="xs"
          onClick={requestCode}
          disabled={phase === "rate_limited" && retrySeconds !== null}
          className="w-full mt-3"
        >
          {t.code_fallback_retry}
        </Button>
      )}
    </div>
  );
}
