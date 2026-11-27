"use client";

import { useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import { TelegramLoginButton } from "@/components/cabinet/telegram-login-button";
import { TelegramLoginCodeFallback } from "@/components/cabinet/telegram-login-code-fallback";
import type { Translations } from "@/lib/i18n";

const PROBE_URL = "https://oauth.telegram.org/auth";
const PROBE_TIMEOUT_MS = 2500;

async function probeTelegramReachable(): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
    await fetch(PROBE_URL, { mode: "no-cors", cache: "no-store", signal: controller.signal });
    clearTimeout(timer);
    return true;
  } catch {
    return false;
  }
}

interface TelegramLoginGateProps {
  t: Translations["login"];
  next: string;
  codeOnly?: boolean;
}

export function TelegramLoginGate({ t, next, codeOnly }: TelegramLoginGateProps) {
  const [reachable, setReachable] = useState<boolean | null>(null);

  useEffect(() => {
    if (codeOnly) return;
    let cancelled = false;
    probeTelegramReachable().then((ok) => {
      if (!cancelled) setReachable(ok);
    });
    return () => {
      cancelled = true;
    };
  }, [codeOnly]);

  if (codeOnly) return <TelegramLoginCodeFallback t={t} next={next} />;

  if (reachable === null) {
    return (
      <div className="w-full h-[46px] flex items-center justify-center gap-2 rounded-lg border border-border text-sm text-muted-foreground">
        <RotateCw size={16} className="motion-safe:animate-spin" />
        {t.checking_connection}
      </div>
    );
  }

  if (reachable) {
    return <TelegramLoginButton t={t} />;
  }

  return <TelegramLoginCodeFallback t={t} next={next} />;
}
