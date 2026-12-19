"use client";

import { useCallback, useEffect, useState } from "react";
import { FadeIn } from "@/components/ui/fade-in";
import { Presence, Reveal } from "@/components/ui/presence";
import { EASE_OUT, FADE_HIDDEN, FADE_VISIBLE } from "@/lib/motion";
import { BalancedDividerLabel } from "@/components/ui/balanced-divider-label";
import { GradientDigits } from "@/components/ui/gradient-digits";
import { NightFlightGame } from "@/components/background/night-flight-game";
import { useBackendHealth } from "@/lib/backend-health";
import type { Locale, Translations } from "@/lib/i18n";
import type { PublicMaintenanceStatus } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

interface ServiceUnavailablePageProps {
  t: Translations["service_unavailable"];
  returnTo: string;
  maintenance: PublicMaintenanceStatus | null;
  lang: Locale;
}

const RECOVERY_HOLD_MS = 700;
const INTRO_EXIT_TRANSITION = { duration: 400, ease: EASE_OUT };

export function ServiceUnavailablePage({ t, returnTo, maintenance, lang }: ServiceUnavailablePageProps) {
  const [gameStarted, setGameStarted] = useState(false);
  const [recovering, setRecovering] = useState(false);
  const [inputHint, setInputHint] = useState<string | null>(null);

  useEffect(() => {
    const touch = window.matchMedia("(pointer: coarse)").matches;
    setInputHint(touch ? t.hint_touch : t.hint_desktop);
  }, [t]);

  const handleRestored = useCallback(() => {
    setRecovering(true);
    window.setTimeout(() => {
      window.location.href = returnTo;
    }, RECOVERY_HOLD_MS);
  }, [returnTo]);

  const { status, secondsToNextCheck, offline } = useBackendHealth(handleRestored);

  return (
    <section className="relative min-h-[calc(100vh-56px)] overflow-hidden">
      <NightFlightGame t={t} frozen={recovering} onStart={() => setGameStarted(true)} />

      <Presence initial={false}>
        {!gameStarted && !recovering && (
          <Reveal
            key="intro"
            from={FADE_VISIBLE}
            to={FADE_VISIBLE}
            exit={FADE_HIDDEN}
            transition={INTRO_EXIT_TRANSITION}
            reducedMotion="opacity"
            className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center text-center px-6"
          >
            <div className="max-w-lg mx-auto">
              {maintenance ? (
                <div className="pointer-events-auto rounded-xl border border-amber-500/30 bg-background/80 p-5 backdrop-blur-md">
                  <p className="mb-3 text-xs font-medium uppercase tracking-[0.2em] text-amber-500/80">{t.maintenance_label}</p>
                  <h1 className="text-2xl md:text-3xl font-semibold tracking-tight mb-3">{t.maintenance_heading}</h1>
                  <p className="text-sm text-muted-foreground leading-relaxed">{maintenance.message || t.maintenance_description}</p>
                  {maintenance.ends_at && (
                    <p className="mt-4 text-xs text-amber-500/80">
                      {t.maintenance_until.replace("{date}", formatDateTime(maintenance.ends_at, lang))}
                    </p>
                  )}
                </div>
              ) : (
                <>
                  <FadeIn custom={0} className="mb-4">
                    <BalancedDividerLabel
                      left={t.label_left}
                      right={t.label_right}
                      className="text-xs font-medium uppercase tracking-[0.3em] text-accent-bright/70"
                    />
                  </FadeIn>
                  <FadeIn custom={0.1} className="mb-4 mx-auto w-[clamp(127px,30vw,507px)]">
                    <GradientDigits value={t.code} />
                  </FadeIn>
                  <FadeIn as="h1" custom={0.2} className="text-2xl md:text-3xl font-semibold tracking-tight mb-3">
                    {t.heading}
                  </FadeIn>
                  <FadeIn as="p" custom={0.3} className="text-sm text-muted-foreground mb-6 leading-relaxed">
                    {t.description}
                  </FadeIn>
                  <FadeIn as="p" custom={0.4} className="text-xs font-medium uppercase tracking-[0.2em] text-accent-bright/80 min-h-[1em]">
                    {inputHint}
                  </FadeIn>
                </>
              )}
            </div>
          </Reveal>
        )}
      </Presence>

      <ConnectionStatusHud t={t} status={status} secondsToNextCheck={secondsToNextCheck} offline={offline} />
    </section>
  );
}

interface ConnectionStatusHudProps {
  t: Translations["service_unavailable"];
  status: "checking" | "unavailable" | "restored";
  secondsToNextCheck: number;
  offline: boolean;
}

function ConnectionStatusHud({ t, status, secondsToNextCheck, offline }: ConnectionStatusHudProps) {
  const label = status === "restored" ? t.status_restored : offline ? t.status_offline : t.status_retrying;

  return (
    <div className="pointer-events-none absolute bottom-4 left-1/2 -translate-x-1/2 z-10 text-center">
      <p
        className={`text-[11px] font-medium uppercase tracking-[0.2em] transition-colors duration-300 ${
          status === "restored" ? "text-accent-bright" : "text-muted-foreground/70"
        }`}
      >
        {label}
        {status === "unavailable" && (
          <span className="text-muted-foreground/40"> · {t.reconnect_countdown.replace("{s}", String(secondsToNextCheck))}</span>
        )}
      </p>
    </div>
  );
}
