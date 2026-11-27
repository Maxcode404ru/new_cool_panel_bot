"use client";

import type { ReactNode } from "react";
import { BalancedDividerLabel } from "@/components/ui/balanced-divider-label";
import { FadeIn } from "@/components/ui/fade-in";
import { GradientDigits } from "@/components/ui/gradient-digits";
import { cn } from "@/lib/utils";

interface StatusPageShellProps {
  background?: ReactNode;
  glowClassName: string;
  label?: { left: string; right: string };
  code?: string;
  heading: string;
  description: string;
  actions: ReactNode;
}

export function StatusPageShell({
  background,
  glowClassName,
  label,
  code,
  heading,
  description,
  actions,
}: StatusPageShellProps) {
  let delay = 0;
  const labelDelay = delay;
  if (label) delay += 0.1;
  const codeDelay = delay;
  if (code) delay += 0.1;
  const headingDelay = delay;
  delay += 0.1;
  const descriptionDelay = delay;
  delay += 0.1;

  return (
    <section className="relative min-h-[calc(100vh-56px)] flex flex-col items-center justify-center text-center px-6 overflow-hidden">
      {background}

      <div
        aria-hidden
        className={cn(
          "glow-accent pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2",
          glowClassName,
        )}
      />

      <div className="relative z-10 max-w-lg mx-auto">
        {label && (
          <FadeIn custom={labelDelay} className="mb-4">
            <BalancedDividerLabel
              left={label.left}
              right={label.right}
              className="text-xs font-medium uppercase tracking-[0.3em] text-accent-bright/70"
            />
          </FadeIn>
        )}

        {code && (
          <FadeIn custom={codeDelay} className="mb-4 mx-auto w-[clamp(127px,30vw,507px)]">
            <GradientDigits value={code} />
          </FadeIn>
        )}

        <FadeIn as="h1" custom={headingDelay} className="text-2xl md:text-3xl font-semibold tracking-tight mb-3">
          {heading}
        </FadeIn>

        <FadeIn as="p" custom={descriptionDelay} className="text-sm text-muted-foreground mb-8 leading-relaxed">
          {description}
        </FadeIn>

        <FadeIn custom={delay}>{actions}</FadeIn>
      </div>
    </section>
  );
}
