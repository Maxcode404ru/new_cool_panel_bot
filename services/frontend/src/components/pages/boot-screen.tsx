"use client";

import { useEffect, useState } from "react";
import { RotateCw } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type BootStage = "interface" | "telegram" | "auth" | "session" | "redirect";

const STAGE_PROGRESS: Record<BootStage, number> = {
  interface: 25,
  telegram: 50,
  auth: 75,
  session: 75,
  redirect: 100,
};

const SLOW_HINT_DELAY_MS = 4_000;

interface BootScreenProps {
  stage: BootStage;
  t: Translations["boot"];
}

export function BootScreen({ stage, t }: BootScreenProps) {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    setSlow(false);
    const timer = window.setTimeout(() => setSlow(true), SLOW_HINT_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [stage]);

  return (
    <main className="relative min-h-screen flex items-center justify-center px-6 overflow-hidden">
      <div
        role="status"
        aria-live="polite"
        aria-label={t.label}
        className="relative z-10 flex w-full max-w-60 flex-col items-center text-center"
      >
        <div className="flex h-12 w-12 items-center justify-center rounded-full border border-border bg-muted/90">
          <RotateCw size={20} aria-hidden className="motion-safe:animate-spin text-muted-foreground" />
        </div>
        <div className="mt-5 h-1.5 w-full rounded-full bg-border overflow-hidden" aria-hidden>
          <div
            className="h-full rounded-full bg-gradient-accent transition-[width] duration-500 ease-out motion-reduce:transition-none"
            style={{ width: `${STAGE_PROGRESS[stage]}%` }}
          />
        </div>
        <p className="mt-3 text-sm text-muted-foreground">{t[stage]}</p>
        <p
          aria-hidden={!slow}
          className={cn(
            "mt-1 min-h-8 text-xs leading-4 text-muted-foreground/70 transition-opacity duration-300 motion-reduce:transition-none",
            slow ? "opacity-100" : "opacity-0",
          )}
        >
          {t.slow_hint}
        </p>
        {/* Without scripts this screen never resolves; explain instead of spinning. */}
        <noscript>
          <p className="mt-1 text-xs leading-4 text-muted-foreground">{t.no_script}</p>
        </noscript>
      </div>
    </main>
  );
}
